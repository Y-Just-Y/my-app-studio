"""Open-Meteo model conditions and a short forecast for the fixed Newark area."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from app.civic_live_http import LiveSourceError, fetch_json

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
PARAMETERS = {
    "latitude": 40.7357,
    "longitude": -74.1724,
    "current": (
        "temperature_2m,apparent_temperature,is_day,weather_code,"
        "wind_speed_10m,precipitation"
    ),
    "daily": (
        "weather_code,temperature_2m_max,temperature_2m_min,"
        "precipitation_probability_max"
    ),
    "timezone": "America/New_York",
    "temperature_unit": "fahrenheit",
    "wind_speed_unit": "mph",
    "precipitation_unit": "inch",
    "forecast_days": 4,
    "timeformat": "unixtime",
}
WEATHER_CODES = {
    0: ("Clear sky", "sunny"),
    1: ("Mainly clear", "sunny"),
    2: ("Partly cloudy", "partly-cloudy"),
    3: ("Overcast", "cloudy"),
    45: ("Fog", "fog"),
    48: ("Rime fog", "fog"),
    51: ("Light drizzle", "rain"),
    53: ("Drizzle", "rain"),
    55: ("Dense drizzle", "rain"),
    56: ("Light freezing drizzle", "rain"),
    57: ("Freezing drizzle", "rain"),
    61: ("Light rain", "rain"),
    63: ("Rain", "rain"),
    65: ("Heavy rain", "rain"),
    66: ("Light freezing rain", "rain"),
    67: ("Freezing rain", "rain"),
    71: ("Light snow", "snow"),
    73: ("Snow", "snow"),
    75: ("Heavy snow", "snow"),
    77: ("Snow grains", "snow"),
    80: ("Light rain showers", "rain"),
    81: ("Rain showers", "rain"),
    82: ("Heavy rain showers", "rain"),
    85: ("Light snow showers", "snow"),
    86: ("Snow showers", "snow"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm with hail", "storm"),
    99: ("Thunderstorm with heavy hail", "storm"),
}


def _number(value, minimum, maximum, *, optional=True):
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise LiveSourceError("invalid_response")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise LiveSourceError("invalid_response") from None
    if not number.is_finite() or not minimum <= number <= maximum:
        raise LiveSourceError("invalid_response")
    return format(number, "f")


def _moment(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise LiveSourceError("invalid_response")
    try:
        return datetime.fromtimestamp(value, timezone.utc)
    except (ValueError, OverflowError, OSError):
        raise LiveSourceError("invalid_response") from None


def _condition(code, *, daytime=True):
    if isinstance(code, bool) or not isinstance(code, int) or code not in WEATHER_CODES:
        raise LiveSourceError("invalid_response")
    condition, scene = WEATHER_CODES[code]
    if not daytime and code in (0, 1):
        scene = "clear-night"
    return condition, scene


def _check_units(raw):
    expected = {
        "current_units": {
            "time": "unixtime",
            "temperature_2m": "°F",
            "apparent_temperature": "°F",
            "wind_speed_10m": "mp/h",
            "precipitation": "inch",
            "weather_code": "wmo code",
        },
        "daily_units": {
            "time": "unixtime",
            "temperature_2m_max": "°F",
            "temperature_2m_min": "°F",
            "precipitation_probability_max": "%",
            "weather_code": "wmo code",
        },
    }
    if any(
        not isinstance(raw.get(section), dict)
        or any(raw[section].get(key) != value for key, value in units.items())
        for section, units in expected.items()
    ):
        raise LiveSourceError("invalid_response")


def _forecast(daily, today):
    fields = (
        "time",
        "weather_code",
        "temperature_2m_max",
        "temperature_2m_min",
        "precipitation_probability_max",
    )
    if not isinstance(daily, dict) or any(
        not isinstance(daily.get(key), list) or len(daily[key]) != 4 for key in fields
    ):
        raise LiveSourceError("invalid_response")
    dates, result = [], []
    for index, epoch in enumerate(daily["time"]):
        day = _moment(epoch).astimezone(ZoneInfo("America/New_York")).date()
        if not today <= day <= today + timedelta(days=3):
            raise LiveSourceError("invalid_response")
        dates.append(day)
        condition, scene = _condition(daily["weather_code"][index])
        high = _number(daily["temperature_2m_max"][index], -100, 150)
        low = _number(daily["temperature_2m_min"][index], -100, 150)
        if high is not None and low is not None and Decimal(low) > Decimal(high):
            raise LiveSourceError("invalid_response")
        if day > today:
            result.append(
                {
                    "date": day.isoformat(),
                    "condition": condition,
                    "scene": scene,
                    "high_f": high,
                    "low_f": low,
                    "rain_chance_pct": _number(
                        daily["precipitation_probability_max"][index], 0, 100
                    ),
                }
            )
    if len(set(dates)) != 4 or len(result) != 3:
        raise LiveSourceError("invalid_response")
    return result


def fetch_weather(*, client=None, now=None):
    """Fetch one model response; coordinates and all requested units are fixed."""
    now = now or datetime.now(timezone.utc)
    raw = fetch_json(FORECAST_URL, params=PARAMETERS, client=client)
    if not isinstance(raw, dict) or raw.get("timezone") != "America/New_York":
        raise LiveSourceError("invalid_response")
    _check_units(raw)
    latitude = _number(raw.get("latitude"), 40.5, 40.95, optional=False)
    longitude = _number(raw.get("longitude"), -74.4, -73.95, optional=False)
    if latitude is None or longitude is None:
        raise LiveSourceError("invalid_response")
    current = raw.get("current")
    if (
        not isinstance(current, dict)
        or isinstance(current.get("is_day"), bool)
        or not isinstance(current.get("is_day"), int)
    ):
        raise LiveSourceError("invalid_response")
    if current["is_day"] not in (0, 1):
        raise LiveSourceError("invalid_response")
    observed = _moment(current.get("time"))
    if not now - timedelta(hours=3) <= observed <= now + timedelta(minutes=30):
        raise LiveSourceError("invalid_response")
    condition, scene = _condition(
        current.get("weather_code"), daytime=bool(current["is_day"])
    )
    as_of = observed.isoformat()
    return {
        "as_of": as_of,
        "source_updated_at": None,
        "source_url": "https://open-meteo.com/en/docs",
        "data": {
            "current": {
                "as_of": as_of,
                "temperature_f": _number(current.get("temperature_2m"), -100, 150),
                "apparent_temperature_f": _number(
                    current.get("apparent_temperature"), -120, 170
                ),
                "weather_code": current["weather_code"],
                "condition": condition,
                "scene": scene,
                "is_day": bool(current["is_day"]),
                "wind_mph": _number(current.get("wind_speed_10m"), 0, 200),
                "precipitation_in": _number(current.get("precipitation"), 0, 20),
            },
            "forecast": _forecast(
                raw.get("daily"), now.astimezone(ZoneInfo("America/New_York")).date()
            ),
            "timezone": "America/New_York",
            "location": "Newark, NJ",
            "attribution_url": "https://open-meteo.com/",
        },
    }
