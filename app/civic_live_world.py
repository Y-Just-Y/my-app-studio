"""Read the IMF's supplied world government-debt ratio, never sum countries."""

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import re

from app.civic_live_http import LiveSourceError, fetch_json

INDICATOR = "GGXWDG_NGDP"
WORLD = "WEOWORLD"
SOURCE_URL = f"https://www.imf.org/external/datamapper/api/v2/{INDICATOR}/{WORLD}"
DEFINITION = (
    "World general-government gross debt as a percentage of GDP; "
    "excludes private-sector debt."
)
_VINTAGE = re.compile(r"World Economic Outlook \((April|October) (\d{4})\)")
_YEAR = re.compile(r"\d{4}")
_MAX_RATIO = Decimal("500")


def _ratio(value):
    """Keep provider precision; reject nonfinite values and obvious unit errors."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise LiveSourceError("invalid_response")
    literal = str(value)
    if len(literal) > 64:
        raise LiveSourceError("invalid_response")
    try:
        number = Decimal(literal)
    except InvalidOperation:
        raise LiveSourceError("invalid_response") from None
    if not number.is_finite() or not Decimal("0") < number <= _MAX_RATIO:
        raise LiveSourceError("invalid_response")
    if abs(number.as_tuple().exponent) > 20:
        raise LiveSourceError("invalid_response")
    rendered = format(number, "f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def _metadata(payload, today):
    """Validate the series identity, publication vintage and forecast boundary."""
    try:
        metadata = payload["indicators"][INDICATOR]
        vintage = metadata["source"]
        match = _VINTAGE.fullmatch(vintage)
        projection = metadata["projection-year"]
        identity = (
            metadata["dataset"] == "WEO"
            and metadata["unit"] == "Percent of GDP"
            and metadata["label"] == "General government gross debt"
        )
        if (
            not identity
            or match is None
            or not isinstance(projection, int)
            or isinstance(projection, bool)
        ):
            raise LiveSourceError("invalid_response")
        year = int(match[2])
        month = 4 if match[1] == "April" else 10
        if (
            not 1980 <= year <= today.year
            or date(year, month, 1) > today
            or not year - 1 <= projection <= year
        ):
            raise LiveSourceError("invalid_response")
    except (KeyError, TypeError, ValueError):
        raise LiveSourceError("invalid_response") from None
    return metadata


def _updated_at(metadata, today):
    """Preserve the original date string; a naive timestamp gains no timezone."""
    value = metadata.get("last-modified")
    if value is None:
        return None
    if not isinstance(value, str):
        raise LiveSourceError("invalid_response")
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        raise LiveSourceError("invalid_response") from None
    if stamp.date() > today:
        raise LiveSourceError("invalid_response")
    return value


def _world_values(payload):
    """The API may ignore filters and include countries and future projections."""
    try:
        values = payload["values"][INDICATOR][WORLD]
        if not isinstance(values, dict) or not values:
            raise LiveSourceError("invalid_response")
        if any(
            not isinstance(year, str) or not _YEAR.fullmatch(year) or int(year) < 1900
            for year in values
        ):
            raise LiveSourceError("invalid_response")
    except (KeyError, TypeError):
        raise LiveSourceError("invalid_response") from None
    return values


def fetch_world_debt(*, client=None, now=None):
    """Return an annual historical estimate and a separately labeled projection."""
    current = now if now is not None else datetime.now(timezone.utc)
    today = current.date() if isinstance(current, datetime) else current
    if not isinstance(today, date):
        raise ValueError("now must be a date or datetime")
    payload = fetch_json(SOURCE_URL, client=client)
    metadata = _metadata(payload, today)
    values = _world_values(payload)
    projection = metadata["projection-year"]
    years = [int(year) for year in values if int(year) < projection]
    if not years:
        raise LiveSourceError("invalid_response")
    year = max(years)
    forecast = None
    if str(projection) in values:
        forecast = {
            "year": projection,
            "ratio_pct_gdp": _ratio(values[str(projection)]),
            "classification": "projection",
        }
    return {
        "as_of": str(year),
        "source_updated_at": _updated_at(metadata, today),
        "source_url": SOURCE_URL,
        "data": {
            "year": year,
            "ratio_pct_gdp": _ratio(values[str(year)]),
            "classification": "estimate",
            "vintage": metadata["source"],
            "definition": DEFINITION,
            "forecast": forecast,
        },
    }
