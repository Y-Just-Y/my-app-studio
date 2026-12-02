"""Isolated test app; never use the learner's runtime data or signing key."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.settings import Settings


@pytest.fixture
def settings(tmp_path):
    """An explicit loopback test environment with a disposable database/key."""
    return Settings(
        mode="development",
        origin="http://127.0.0.1:8000",
        database=Path(tmp_path) / "test.sqlite3",
        secret="test-only-" + "a" * 48,
    )


@pytest.fixture
def client(settings):
    """Drive HTTP through the real app and isolated SQLite services."""
    with TestClient(create_app(settings), base_url=settings.origin) as browser:
        yield browser


@pytest.fixture
def source_document():
    """One synthetic record shared without importing another collected test module."""
    return {
        "source_id": "newark-meeting-71",
        "title": "Controlled council listing",
        "heading": "Meeting schedule",
        "url": "https://webapi.legistar.com/v1/newark/events/71",
        "text": "ORIGINAL_PASSAGE_MARKER: the listing schedules a council meeting. "
        "A listing does not establish occurrence or passage.",
        "fetched_at": "2026-12-02T16:00:00+00:00",
        "source_updated_at": "2026-12-01T12:00:00",
        "metadata": {
            "kind": "meeting",
            "event_id": 71,
            "meeting_date": "2026-12-02",
            "meeting_time": "12:30 PM",
            "timezone": "America/New_York",
            "location": "Council Chamber",
            "private_operator_note": "source_reader_private_canary_1984",
        },
    }


@pytest.fixture
def source_cache():
    """Controlled Census/weather data; no provider or sibling test is consulted."""
    now = datetime.now(timezone.utc)
    stamp, year = now.isoformat(), now.year - 1
    cities = []
    for name, geoid, population, income, poverty in (
        ("Newark", "3451000", "300001", "65001", "20.9"),
        ("Jersey City", "3436000", "250000", "80000", "15.7"),
        ("Paterson", "3457000", "150000", "45000", "25.4"),
    ):
        metrics = {
            field: {
                "estimate": estimate,
                "moe": margin,
                "estimate_annotation": None,
                "moe_annotation": None,
            }
            for field, estimate, margin in (
                ("population", population, "100"),
                ("median_household_income", income, "1500"),
                ("poverty_pct", poverty, "1.1"),
                ("poverty_universe", population, "100"),
            )
        }
        cities.append({"name": name, "geoid": geoid, **metrics})
    readings = {
        "census": (str(year), {"year": year, "cities": cities}),
        "weather": (
            stamp,
            {
                "current": dict(
                    zip(
                        (
                            "as_of",
                            "weather_code",
                            "is_day",
                            "temperature_f",
                            "apparent_temperature_f",
                            "wind_mph",
                            "precipitation_in",
                        ),
                        (stamp, 0, False, "40.1", "35.4", "4.7", "0"),
                    )
                ),
                "forecast": [
                    {
                        "date": (now + timedelta(days=offset)).date().isoformat(),
                        "condition": "Clear sky",
                        "scene": "sunny",
                        "high_f": "49",
                        "low_f": "35",
                        "rain_chance_pct": "10",
                    }
                    for offset in (1, 2, 3)
                ],
            },
        ),
    }
    return {
        "schema_version": 1,
        "sources": {
            name: {
                "payload": {"as_of": period, "data": data, "source_updated_at": None},
                "fetched_at": stamp,
                "last_attempt_at": stamp,
                "error_code": None,
            }
            for name, (period, data) in readings.items()
        },
    }
