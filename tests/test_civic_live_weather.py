"""Weather/model interpretation and bounded public HTTP checks use no live calls."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from zoneinfo import ZoneInfo

import httpx
import pytest

from app import civic_live_weather as weather
from app.civic_live_http import LiveSourceError, fetch_json

NOW = datetime(2026, 12, 1, 4, tzinfo=timezone.utc)


@pytest.fixture(name="forecast")
def fixture_forecast():
    """A controlled midnight-in-Newark timeline with distinct full forecast days."""
    day = NOW.astimezone(ZoneInfo("America/New_York")).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return {
        "latitude": 40.74,
        "longitude": -74.18,
        "timezone": "America/New_York",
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
            "weather_code": "wmo code",
            "temperature_2m_max": "°F",
            "temperature_2m_min": "°F",
            "precipitation_probability_max": "%",
        },
        "current": {
            "time": int(NOW.timestamp()),
            "is_day": 0,
            "weather_code": 0,
            "temperature_2m": 40.4,
            "apparent_temperature": 34.2,
            "wind_speed_10m": 0,
            "precipitation": 0,
        },
        "daily": {
            "time": [int((day + timedelta(days=n)).timestamp()) for n in range(4)],
            "weather_code": [0, 3, 63, 73],
            "temperature_2m_max": [48, 45, 46, 32],
            "temperature_2m_min": [34, 32, 33, 21],
            "precipitation_probability_max": [0, 0, 70, 90],
        },
    }


def _read(value):
    def handler(request):
        assert request.url.host == "api.open-meteo.com"
        assert request.url.params["timeformat"] == "unixtime"
        assert request.url.params["forecast_days"] == "4"
        assert not request.url.params.get("apikey")
        return httpx.Response(200, json=value)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return weather.fetch_weather(client=client, now=NOW)


def test_night_model_conditions_and_next_full_days_preserve_zero_and_units(forecast):
    result = _read(forecast)
    current = result["data"]["current"]
    assert result["as_of"] == NOW.isoformat()
    assert current["scene"] == "clear-night" and current["is_day"] is False
    assert current["temperature_f"] == "40.4"
    assert current["wind_mph"] == current["precipitation_in"] == "0"
    days = result["data"]["forecast"]
    assert [row["date"] for row in days] == ["2026-12-01", "2026-12-02", "2026-12-03"]
    assert days[0]["rain_chance_pct"] == "0"
    assert [row["scene"] for row in days] == ["cloudy", "rain", "snow"]
    assert result["source_updated_at"] is None


@pytest.mark.parametrize(
    ("code", "scene"),
    [(0, "sunny"), (2, "partly-cloudy"), (3, "cloudy"), (63, "rain"), (73, "snow")],
)
def test_animation_scene_follows_documented_weather_code(forecast, code, scene):
    forecast["current"].update(is_day=1, weather_code=code)
    assert _read(forecast)["data"]["current"]["scene"] == scene


@pytest.mark.parametrize(
    "failure",
    [
        "units",
        "old",
        "future",
        "geography",
        "boolean",
        "unknown",
        "nan",
        "dates",
        "range",
    ],
)
def test_invalid_or_stale_model_response_cannot_look_current(forecast, failure):
    if failure == "units":
        forecast["current_units"]["temperature_2m"] = "°C"
    elif failure == "old":
        forecast["current"]["time"] -= 4 * 3600
    elif failure == "future":
        forecast["current"]["time"] += 2 * 3600
    elif failure == "geography":
        forecast["latitude"] = 35.0
    elif failure == "boolean":
        forecast["current"]["is_day"] = True
    elif failure == "unknown":
        forecast["current"]["weather_code"] = 97
    elif failure == "nan":
        forecast["current"]["temperature_2m"] = "NaN"
    elif failure == "dates":
        forecast["daily"]["time"][3] = forecast["daily"]["time"][2]
    else:
        forecast["daily"]["temperature_2m_min"][1] = 100
    with pytest.raises(LiveSourceError):
        _read(forecast)


def test_null_measurements_are_missing_values_not_fake_zero(forecast):
    forecast["current"]["temperature_2m"] = None
    forecast["daily"]["temperature_2m_max"][1] = None
    result = _read(deepcopy(forecast))
    assert result["data"]["current"]["temperature_f"] is None
    assert result["data"]["forecast"][0]["high_f"] is None


def test_public_http_rejects_redirects_oversize_and_keyed_error_text(monkeypatch):
    secret = "synthetic-private-key-not-for-output"
    for mode in ("redirect", "oversize", "timeout"):

        def handler(_request):
            if mode == "redirect":
                return httpx.Response(
                    302, headers={"Location": "https://evil.invalid/" + secret}
                )
            if mode == "oversize":
                return httpx.Response(
                    200,
                    content=json.dumps({"data": "x" * 150}),
                    headers={"Content-Type": "application/json"},
                )
            raise httpx.ReadTimeout(secret)

        monkeypatch.setattr("app.civic_live_http.MAX_RESPONSE_BYTES", 100)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(LiveSourceError) as failed:
                fetch_json("https://api.open-meteo.com/v1/forecast", client=client)
        assert secret not in str(failed.value)
