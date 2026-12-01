"""Controlled provider contracts; every external response here is mocked."""

from copy import deepcopy
from datetime import datetime, timezone
import json

import httpx
import pytest

from app import civic_live_economy as economy
from app.civic_live_http import LiveSourceError

NOW = datetime(2026, 11, 30, 23, 0, tzinfo=timezone.utc)
TEST_KEY = "unit_test_census_placeholder_not_a_valid_key"
TREASURY_ROW = {
    "record_date": "2026-11-27",
    "tot_pub_debt_out_amt": "40822875319521.59",
    "debt_held_public_amt": "33000473233647.08",
    "intragov_hold_amt": "7822402085874.51",
}


@pytest.fixture(autouse=True)
def no_inherited_census_key(monkeypatch):
    """Tests never read or use the learner's private Census configuration."""
    monkeypatch.setenv("CENSUS_API_KEY", "")


def _catalog(year):
    return {"dataset": [{"c_vintage": year, "c_dataset": ["acs", "acs1", "subject"]}]}


def _city_response():
    """Synthetic values test shape/units; these are not actual city statistics."""
    header = (
        ["NAME"]
        + [
            prefix + suffix
            for prefix in economy.METRICS.values()
            for suffix in ("E", "M", "EA", "MA")
        ]
        + ["state", "place"]
    )
    rows = []
    for name, place in zip(economy.CITIES, economy.PLACES):
        rows.append(
            [
                f"{name} city, New Jersey",
                "300000",
                "1000",
                None,
                None,
                "65000",
                "1500",
                None,
                None,
                "22.5",
                "2.1",
                None,
                None,
                "290000",
                "1200",
                None,
                None,
                "34",
                place,
            ]
        )
    return [header, *rows]


def _set_cell(response, field, value, *, place="51000"):
    index = response[0].index(field)
    row = next(row for row in response[1:] if row[-1] == place)
    row[index] = value


def _census_transport(data=None, *, catalog=None, data_status=200):
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.host == "api.census.gov"
        if request.url.path.endswith("/2026/acs/acs1/subject.json"):
            return httpx.Response(404, json={})
        if request.url.path.endswith("/2025/acs/acs1/subject.json"):
            return httpx.Response(
                200, json=catalog if catalog is not None else _catalog(2025)
            )
        assert request.url.path == "/data/2025/acs/acs1/subject"
        if data_status == 302:
            return httpx.Response(
                302,
                headers={"Location": "https://api.census.gov/data/missing_key.html"},
            )
        return httpx.Response(
            data_status, json=data if data is not None else _city_response()
        )

    return httpx.MockTransport(handler), requests


def test_treasury_uses_one_dated_usd_row_without_a_key():
    requests = []

    def handler(request):
        requests.append(request)
        assert str(request.url).startswith(economy.TREASURY_API + "?")
        assert request.url.params["sort"] == "-record_date"
        assert request.url.params["page[size]"] == "1"
        assert "key" not in request.url.params
        assert request.url.params["fields"].split(",") == [
            "record_date",
            "tot_pub_debt_out_amt",
            "debt_held_public_amt",
            "intragov_hold_amt",
        ]
        return httpx.Response(200, json={"data": [TREASURY_ROW]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = economy.fetch_treasury(client=client, now=NOW)
    assert len(requests) == 1
    assert result == {
        "as_of": "2026-11-27",
        "source_updated_at": None,
        "source_url": economy.TREASURY_SOURCE,
        "data": {
            "total_usd": "40822875319521.59",
            "held_by_public_usd": "33000473233647.08",
            "intragovernmental_usd": "7822402085874.51",
            "record_date": "2026-11-27",
        },
    }


@pytest.mark.parametrize(
    "change",
    [
        {"tot_pub_debt_out_amt": "40822875319521.58"},
        {"tot_pub_debt_out_amt": 40822875319521.59},
        {"tot_pub_debt_out_amt": "NaN"},
        {"tot_pub_debt_out_amt": "Infinity"},
        {"tot_pub_debt_out_amt": "1e100000"},
        {"tot_pub_debt_out_amt": "9" * 23},
        {"debt_held_public_amt": "-5.00"},
        {"tot_pub_debt_out_amt": "40822875319521.590001"},
        {"record_date": "2026-12-01"},
        {"record_date": "20261127"},
    ],
)
def test_treasury_rejects_wrong_totals_dates_or_unsafe_decimal_inputs(change):
    row = {**TREASURY_ROW, **change}
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json={"data": [row]})
        )
    ) as client:
        with pytest.raises(LiveSourceError) as error:
            economy.fetch_treasury(client=client, now=NOW)
    assert error.value.code == "invalid_response"


@pytest.mark.parametrize(
    "response",
    [{}, {"data": []}, {"data": [TREASURY_ROW, TREASURY_ROW]}, {"data": ["wrong"]}],
)
def test_treasury_requires_exactly_one_source_row(response):
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json=response)
        )
    ) as client:
        with pytest.raises(LiveSourceError, match="validation"):
            economy.fetch_treasury(client=client, now=NOW)


def test_treasury_does_not_require_debt_to_increase_or_use_binary_floats():
    row = {
        **TREASURY_ROW,
        "tot_pub_debt_out_amt": "0.30",
        "debt_held_public_amt": "0.10",
        "intragov_hold_amt": "0.20",
    }
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json={"data": [row]})
        )
    ) as client:
        assert (
            economy.fetch_treasury(client=client, now=NOW)["data"]["total_usd"]
            == "0.30"
        )


def test_missing_key_makes_no_network_calls_even_for_discovery():
    def forbidden(_request):
        raise AssertionError("Missing Census key must fail before HTTP.")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
        with pytest.raises(LiveSourceError) as error:
            economy.fetch_census(client=client, now=NOW)
    assert error.value.code == "key_required"


def test_census_common_vintage_geography_order_moe_units_and_secret_isolation():
    data = _city_response()
    data[1:] = list(reversed(data[1:]))
    transport, requests = _census_transport(data)
    with httpx.Client(transport=transport) as client:
        result = economy.fetch_census(client=client, key=TEST_KEY, now=NOW)
    assert len(requests) == 3
    assert requests[-1].url.params["key"] == TEST_KEY
    assert requests[-1].url.params["for"] == "place:51000,36000,57000"
    assert requests[-1].url.params["in"] == "state:34"
    assert result["as_of"] == "2025" and result["source_updated_at"] is None
    assert result["data"]["dataset"] == "ACS 1-year subject tables"
    assert result["data"]["year"] == 2025
    assert [city["name"] for city in result["data"]["cities"]] == list(economy.CITIES)
    assert [city["geoid"] for city in result["data"]["cities"]] == [
        "3451000",
        "3436000",
        "3457000",
    ]
    assert result["data"]["cities"][0]["poverty_pct"] == {
        "estimate": "22.5",
        "moe": "2.1",
        "estimate_annotation": None,
        "moe_annotation": None,
    }
    assert "2025" in result["data"]["definitions"]["median_household_income"]
    assert "percentage points" in result["data"]["definitions"]["poverty_pct"]
    assert TEST_KEY not in json.dumps(result)
    assert "key=" not in result["source_url"]


def test_census_environment_key_is_server_side_and_explicit_empty_overrides_it(
    monkeypatch,
):
    monkeypatch.setenv("CENSUS_API_KEY", TEST_KEY)
    transport, requests = _census_transport()
    with httpx.Client(transport=transport) as client:
        economy.fetch_census(client=client, now=NOW)
        with pytest.raises(LiveSourceError) as error:
            economy.fetch_census(client=client, key="", now=NOW)
    assert error.value.code == "key_required" and len(requests) == 3


def test_census_sentinels_controlled_moe_and_censored_median_preserve_annotations():
    data = _city_response()
    _set_cell(data, "S0101_C01_001M", "-555555555")
    _set_cell(data, "S0101_C01_001MA", "*****")
    _set_cell(data, "S1901_C01_012E", "250000")
    _set_cell(data, "S1901_C01_012EA", "250,000+")
    _set_cell(data, "S1701_C03_001E", "-999999999", place="57000")
    transport, _requests = _census_transport(data)
    with httpx.Client(transport=transport) as client:
        cities = economy.fetch_census(client=client, key=TEST_KEY, now=NOW)["data"][
            "cities"
        ]
    assert cities[0]["population"]["moe"] is None
    assert cities[0]["population"]["moe_annotation"] == "*****"
    assert cities[0]["median_household_income"]["estimate"] is None
    assert cities[0]["median_household_income"]["estimate_annotation"] == "250,000+"
    assert cities[2]["poverty_pct"]["estimate"] is None
    assert cities[2]["poverty_pct"]["estimate_annotation"] == "N"


@pytest.mark.parametrize(
    "field,value",
    [
        ("S0101_C01_001E", "-5"),
        ("S0101_C01_001E", "300000.5"),
        ("S1901_C01_012E", "NaN"),
        ("S1901_C01_012E", "9" * 23),
        ("S1701_C03_001E", "100.1"),
        ("S1701_C03_001E", {}),
        ("S1701_C03_001M", "-0.1"),
        ("S1701_C03_001MA", []),
    ],
)
def test_census_rejects_invalid_estimates_moe_or_annotation_types(field, value):
    data = _city_response()
    _set_cell(data, field, value)
    transport, _requests = _census_transport(data)
    with httpx.Client(transport=transport) as client:
        with pytest.raises(LiveSourceError) as error:
            economy.fetch_census(client=client, key=TEST_KEY, now=NOW)
    assert error.value.code == "invalid_response"


@pytest.mark.parametrize(
    "change",
    [
        "duplicate_header",
        "missing_column",
        "duplicate_city",
        "wrong_state",
        "wrong_city",
        "wrong_name",
        "missing_row",
    ],
)
def test_census_rejects_ambiguous_headers_or_geographies(change):
    data = _city_response()
    if change == "duplicate_header":
        data[0][-1] = data[0][-2]
    elif change == "missing_column":
        data[0][1] = "unknown_variable"
    elif change == "duplicate_city":
        data[2] = deepcopy(data[1])
    elif change == "wrong_state":
        data[1][-2] = "33"
    elif change == "wrong_city":
        data[1][-1] = "99999"
    elif change == "wrong_name":
        data[1][0] = "Another city, New Jersey"
    else:
        data.pop()
    transport, _requests = _census_transport(data)
    with httpx.Client(transport=transport) as client:
        with pytest.raises(LiveSourceError) as error:
            economy.fetch_census(client=client, key=TEST_KEY, now=NOW)
    assert error.value.code == "invalid_response"


def test_census_catalog_must_match_the_requested_product_and_vintage():
    transport, requests = _census_transport(catalog=_catalog(2024))
    with httpx.Client(transport=transport) as client:
        with pytest.raises(LiveSourceError) as error:
            economy.fetch_census(client=client, key=TEST_KEY, now=NOW)
    assert error.value.code == "invalid_response"
    assert len(requests) == 2


@pytest.mark.parametrize(
    "status,code", [(302, "key_required"), (429, "rate_limited"), (503, "unavailable")]
)
def test_census_http_failure_is_not_retried_or_used_as_year_fallback(status, code):
    transport, requests = _census_transport(data_status=status)
    with httpx.Client(transport=transport) as client:
        with pytest.raises(LiveSourceError) as error:
            economy.fetch_census(client=client, key=TEST_KEY, now=NOW)
    assert error.value.code == code
    assert len(requests) == 3
    assert TEST_KEY not in str(error.value) and TEST_KEY not in repr(error.value)


def test_catalog_discovery_falls_back_only_for_404_and_stops_after_three():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(404, json={})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(LiveSourceError) as error:
            economy.discover_census_year(client=client, now=NOW)
    assert error.value.code == "unavailable" and len(requests) == 3


@pytest.mark.parametrize(
    "status,code", [(429, "rate_limited"), (503, "unavailable"), (302, "key_required")]
)
def test_catalog_auth_rate_and_server_errors_never_select_an_older_year(status, code):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            status,
            json={},
            headers={"Location": "https://api.census.gov/data/missing_key.html"},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(LiveSourceError) as error:
            economy.fetch_census(client=client, key=TEST_KEY, now=NOW)
    assert error.value.code == code and len(requests) == 1


def test_network_exception_with_keyed_url_is_sanitized():
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("subject.json"):
            return httpx.Response(200, json=_catalog(2025))
        raise httpx.ConnectError(f"Synthetic failure at {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(LiveSourceError) as error:
            economy.fetch_census(client=client, key=TEST_KEY, now=datetime(2025, 12, 1))
    assert error.value.code == "unavailable" and len(requests) == 2
    assert TEST_KEY not in str(error.value) and "key=" not in str(error.value)


def _future_groups():
    definitions = {
        "S0101_C01_001": ("Total!!Total population", "Age and Sex"),
        "S1901_C01_012": (
            "Households!!Median income (dollars)",
            "Income in the Past 12 Months (in 2026 Inflation-Adjusted Dollars)",
        ),
        "S1701_C03_001": (
            "Percent below poverty level!!Population for whom poverty status is determined",
            "Poverty Status in the Past 12 Months",
        ),
        "S1701_C01_001": (
            "Total!!Population for whom poverty status is determined",
            "Poverty Status in the Past 12 Months",
        ),
    }
    groups = {name: {"variables": {}} for name in ("S0101", "S1901", "S1701")}
    for prefix, (label, concept) in definitions.items():
        for suffix, kind in (("E", "Estimate"), ("M", "Margin of Error")):
            groups[prefix[:5]]["variables"][prefix + suffix] = {
                "label": kind + "!!" + label,
                "concept": concept,
            }
    return groups


@pytest.mark.parametrize(
    "change", [None, "income_year", "poverty_universe", "moe_label"]
)
def test_future_vintage_requires_matching_units_universe_and_moe_contract(change):
    groups = _future_groups()
    if change == "income_year":
        groups["S1901"]["variables"]["S1901_C01_012E"][
            "concept"
        ] = "Income in 2025 dollars"
    elif change == "poverty_universe":
        groups["S1701"]["variables"]["S1701_C03_001E"][
            "label"
        ] = "Estimate!!Percent!!All residents"
    elif change == "moe_label":
        groups["S0101"]["variables"]["S0101_C01_001M"][
            "label"
        ] = "Estimate!!A different measure"
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.path.startswith("/data/2026/acs/acs1/subject")
        if request.url.path.endswith("subject.json"):
            return httpx.Response(200, json=_catalog(2026))
        if "/groups/" in request.url.path:
            return httpx.Response(
                200, json=groups[request.url.path.split("/")[-1][:-5]]
            )
        return httpx.Response(200, json=_city_response())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        if change:
            with pytest.raises(LiveSourceError) as error:
                economy.fetch_census(client=client, key=TEST_KEY, now=NOW)
            assert error.value.code == "invalid_response"
            assert all("key" not in request.url.params for request in requests)
        else:
            result = economy.fetch_census(client=client, key=TEST_KEY, now=NOW)
            assert result["as_of"] == "2026" and result["data"]["year"] == 2026
            assert "2026" in result["data"]["definitions"]["median_household_income"]
            assert len(requests) == 5


@pytest.mark.parametrize("unpublished", ["data", "groups"])
def test_prepublication_catalog_does_not_hide_usable_previous_year(unpublished):
    groups = _future_groups()
    requests = []

    def handler(request):
        requests.append(request)
        path = request.url.path
        if path.endswith("/2026/acs/acs1/subject.json"):
            return httpx.Response(200, json=_catalog(2026))
        if path.endswith("/2025/acs/acs1/subject.json"):
            return httpx.Response(200, json=_catalog(2025))
        if "/groups/" in path:
            if unpublished == "groups":
                return httpx.Response(404, json={})
            return httpx.Response(200, json=groups[path.split("/")[-1][:-5]])
        if path.endswith("/2026/acs/acs1/subject"):
            return httpx.Response(404, json={})
        assert path.endswith("/2025/acs/acs1/subject")
        return httpx.Response(200, json=_city_response())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = economy.fetch_census(client=client, key=TEST_KEY, now=NOW)
    assert result["as_of"] == "2025" and result["data"]["year"] == 2025
    assert "2025" in result["data"]["definitions"]["median_household_income"]
    assert all("/2024/" not in request.url.path for request in requests)
