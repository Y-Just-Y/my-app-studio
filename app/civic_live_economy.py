"""Dated Treasury and comparable ACS estimates; no browser keys or extrapolation."""

from datetime import date, datetime, timezone
from decimal import Decimal
import os
import re

from app.civic_live_http import LiveSourceError, fetch_json

TREASURY_API = (
    "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
    "v2/accounting/od/debt_to_penny"
)
TREASURY_SOURCE = "https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/"
CENSUS_BASE = "https://api.census.gov/data"
CENSUS_SOURCE = "https://www.census.gov/data/developers/data-sets/acs-1year.html"
VERIFIED_CENSUS_YEAR = 2025
METRICS = {
    "population": "S0101_C01_001",
    "median_household_income": "S1901_C01_012",
    "poverty_pct": "S1701_C03_001",
    "poverty_universe": "S1701_C01_001",
}
CITIES = ("Newark", "Jersey City", "Paterson")
PLACES = ("51000", "36000", "57000")
SENTINELS = {
    "-666666666": "-",
    "-999999999": "N",
    "-888888888": "(X)",
    "-222222222": "**",
    "-333333333": "***",
    "-555555555": "*****",
}


def _day(now):
    value = now if now is not None else datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise LiveSourceError("invalid_response")


def _number(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{1,22}(?:\.[0-9]{1,6})?", value
    ):
        raise LiveSourceError("invalid_response")
    return Decimal(value)


def fetch_treasury(*, client=None, now=None):
    """Return one published gross-debt row, including its same-date components."""
    fields = ("tot_pub_debt_out_amt", "debt_held_public_amt", "intragov_hold_amt")
    response = fetch_json(
        TREASURY_API,
        params={
            "fields": "record_date," + ",".join(fields),
            "sort": "-record_date",
            "page[size]": "1",
        },
        client=client,
    )
    rows = response.get("data") if isinstance(response, dict) else None
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise LiveSourceError("invalid_response")
    row = rows[0]
    try:
        record_date = date.fromisoformat(row["record_date"])
    except (KeyError, TypeError, ValueError):
        raise LiveSourceError("invalid_response") from None
    if record_date.isoformat() != row["record_date"] or record_date > _day(now):
        raise LiveSourceError("invalid_response")
    amounts = [_number(row.get(field)) for field in fields]
    if any(amount.as_tuple().exponent < -2 for amount in amounts):
        raise LiveSourceError("invalid_response")
    if amounts[0] != amounts[1] + amounts[2]:
        raise LiveSourceError("invalid_response")
    return {
        "as_of": record_date.isoformat(),
        "source_updated_at": None,
        "source_url": TREASURY_SOURCE,
        "data": {
            "total_usd": format(amounts[0], ".2f"),
            "held_by_public_usd": format(amounts[1], ".2f"),
            "intragovernmental_usd": format(amounts[2], ".2f"),
            "record_date": record_date.isoformat(),
        },
    }


def discover_census_year(*, client=None, now=None):
    """Find the latest verified metadata vintage; data availability is checked later."""
    for year in _census_years(client, now):
        return year
    raise LiveSourceError("unavailable")


def _census_years(client, now):
    """Probe at most three vintages; only an actual 404 permits an older year."""
    for year in range(_day(now).year, _day(now).year - 3, -1):
        try:
            catalog = fetch_json(
                f"{CENSUS_BASE}/{year}/acs/acs1/subject.json", client=client
            )
        except LiveSourceError as error:
            if getattr(error, "status_code", None) == 404:
                continue
            raise
        if not isinstance(catalog, dict) or not isinstance(
            catalog.get("dataset"), list
        ):
            raise LiveSourceError("invalid_response")
        matches = [
            row
            for row in catalog["dataset"]
            if isinstance(row, dict)
            and row.get("c_vintage") == year
            and row.get("c_dataset") == ["acs", "acs1", "subject"]
        ]
        if len(matches) != 1:
            raise LiveSourceError("invalid_response")
        if year != VERIFIED_CENSUS_YEAR:
            try:
                _verify_census_contract(year, client)
            except LiveSourceError as error:
                if error.status_code == 404:
                    continue
                raise
        yield year


def _verify_census_contract(year, client):
    """New vintages must preserve the exact variable/universe/currency meanings."""
    expected = {
        "S0101": {"S0101_C01_001E": "Estimate!!Total!!Total population"},
        "S1901": {"S1901_C01_012E": "Estimate!!Households!!Median income (dollars)"},
        "S1701": {
            "S1701_C03_001E": "Estimate!!Percent below poverty level!!Population "
            "for whom poverty status is determined",
            "S1701_C01_001E": "Estimate!!Total!!Population for whom poverty "
            "status is determined",
        },
    }
    for group, fields in expected.items():
        response = fetch_json(
            f"{CENSUS_BASE}/{year}/acs/acs1/subject/groups/{group}.json", client=client
        )
        variables = response.get("variables") if isinstance(response, dict) else None
        if not isinstance(variables, dict):
            raise LiveSourceError("invalid_response")
        for field, label in fields.items():
            for code, expected_label in (
                (field, label),
                (field[:-1] + "M", label.replace("Estimate!!", "Margin of Error!!", 1)),
            ):
                value = variables.get(code)
                if not isinstance(value, dict) or value.get("label") != expected_label:
                    raise LiveSourceError("invalid_response")
                if group == "S1901" and value.get("concept") != (
                    f"Income in the Past 12 Months (in {year} "
                    "Inflation-Adjusted Dollars)"
                ):
                    raise LiveSourceError("invalid_response")


def _annotation(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > 100:
        raise LiveSourceError("invalid_response")
    return value


def _cell(value, annotation, *, percent=False):
    annotation = _annotation(annotation)
    if value is None:
        return None, annotation
    if not isinstance(value, str):
        raise LiveSourceError("invalid_response")
    if value in SENTINELS:
        return None, annotation or SENTINELS.get(value)
    number = _number(value)
    if percent and number > 100:
        raise LiveSourceError("invalid_response")
    if not percent and number != number.to_integral_value():
        raise LiveSourceError("invalid_response")
    # Censored medians and other annotated values are not exact comparable numbers.
    if annotation:
        return None, annotation
    return format(number, "f"), None


def _metric(row, name, prefix):
    estimate, estimate_annotation = _cell(
        row[prefix + "E"], row[prefix + "EA"], percent=name == "poverty_pct"
    )
    moe, moe_annotation = _cell(
        row[prefix + "M"], row[prefix + "MA"], percent=name == "poverty_pct"
    )
    return {
        "estimate": estimate,
        "moe": moe,
        "estimate_annotation": estimate_annotation,
        "moe_annotation": moe_annotation,
    }


def _census_rows(response, fields):
    if not isinstance(response, list) or len(response) != len(CITIES) + 1:
        raise LiveSourceError("invalid_response")
    header = response[0]
    if not isinstance(header, list) or any(not isinstance(key, str) for key in header):
        raise LiveSourceError("invalid_response")
    if len(set(header)) != len(header) or set(header) != set(fields) | {
        "state",
        "place",
    }:
        raise LiveSourceError("invalid_response")
    rows = {}
    for values in response[1:]:
        if not isinstance(values, list) or len(values) != len(header):
            raise LiveSourceError("invalid_response")
        row = dict(zip(header, values))
        if row["state"] != "34" or row["place"] not in PLACES or row["place"] in rows:
            raise LiveSourceError("invalid_response")
        name = CITIES[PLACES.index(row["place"])]
        if row["NAME"] != f"{name} city, New Jersey":
            raise LiveSourceError("invalid_response")
        rows[row["place"]] = {
            "name": name,
            "geoid": "34" + row["place"],
            **{name: _metric(row, name, prefix) for name, prefix in METRICS.items()},
        }
    return [rows[place] for place in PLACES]


def fetch_census(*, client=None, key=None, now=None):
    """Read one comparable annual vintage; missing keys make no network request."""
    key = key if key is not None else os.getenv("CENSUS_API_KEY", "")
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", key):
        raise LiveSourceError("key_required")
    fields = ["NAME"] + [
        prefix + suffix
        for prefix in METRICS.values()
        for suffix in ("E", "M", "EA", "MA")
    ]
    for year in _census_years(client, now):
        try:
            response = fetch_json(
                f"{CENSUS_BASE}/{year}/acs/acs1/subject",
                params={
                    "get": ",".join(fields),
                    "for": "place:" + ",".join(PLACES),
                    "in": "state:34",
                    "key": key,
                },
                client=client,
            )
        except LiveSourceError as error:
            if error.status_code == 404:
                continue
            raise
        return _census_result(year, response, fields)
    raise LiveSourceError("unavailable")


def census_definitions(year):
    """Keep provider output and public cache reconstruction on the same definitions."""
    return {
        "population": "ACS total population estimate; not a current headcount.",
        "median_household_income": f"Household median, in {year} "
        "inflation-adjusted US dollars.",
        "poverty_pct": "Percent below poverty level among people for whom "
        "poverty status is determined; MOE is percentage points.",
        "poverty_universe": "Population for whom poverty status is determined.",
        "moe": "Published margins of error use 90% confidence. Controlled "
        "or unavailable MOEs retain their Census annotation.",
    }


def _census_result(year, response, fields):
    return {
        "as_of": str(year),
        "source_updated_at": None,
        "source_url": CENSUS_SOURCE,
        "data": {
            "year": year,
            "dataset": "ACS 1-year subject tables",
            "cities": _census_rows(response, fields),
            "definitions": census_definitions(year),
        },
    }
