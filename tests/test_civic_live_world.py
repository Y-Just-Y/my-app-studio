"""Offline IMF-shape fixtures; these do not claim forecast or economic accuracy."""

from copy import deepcopy
from datetime import date, datetime, timezone
import json

import httpx
import pytest

from app.civic_live_http import LiveSourceError
from app.civic_live_world import INDICATOR, SOURCE_URL, fetch_world_debt

NOW = datetime(2026, 11, 30, 23, 30, tzinfo=timezone.utc)


@pytest.fixture(name="payload")
def fixture_payload():
    """Use the verified response structure, including ignored filter results."""
    return {
        "indicators": {
            INDICATOR: {
                "label": "General government gross debt",
                "source": "World Economic Outlook (October 2026)",
                "unit": "Percent of GDP",
                "dataset": "WEO",
                "projection-year": 2026,
                "last-modified": "2026-10-08 14:43:40",
            }
        },
        "values": {
            INDICATOR: {
                "USA": {"2025": 123.4, "2026": 129.9},
                "WEOWORLD": {
                    "2023": 90.9,
                    "2024": 91.9,
                    "2025": 94,
                    "2026": 94.6,
                    "2031": 101.5,
                },
            }
        },
        "api": {"version": "2", "output-method": "json"},
    }


def fetch(payload, *, now=NOW, status=200):
    """Exercise the real shared HTTP helper with a deterministic transport."""
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            status,
            content=json.dumps(payload).encode(),
            headers={"content-type": "application/json"},
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = fetch_world_debt(client=client, now=now)
    assert len(requests) == 1
    assert str(requests[0].url) == SOURCE_URL
    assert "authorization" not in requests[0].headers
    return result


def test_selects_supplied_world_estimate_and_labels_projection_separately(payload):
    result = fetch(payload)
    assert result["as_of"] == "2025"
    assert result["source_url"] == SOURCE_URL
    assert result["source_updated_at"] == "2026-10-08 14:43:40"
    assert result["data"] == {
        "year": 2025,
        "ratio_pct_gdp": "94",
        "classification": "estimate",
        "vintage": "World Economic Outlook (October 2026)",
        "definition": (
            "World general-government gross debt as a percentage of GDP; "
            "excludes private-sector debt."
        ),
        "forecast": {
            "year": 2026,
            "ratio_pct_gdp": "94.6",
            "classification": "projection",
        },
    }


def test_new_vintage_uses_new_past_year_without_hardcoded_2025(payload):
    metadata = payload["indicators"][INDICATOR]
    metadata.update(
        source="World Economic Outlook (April 2027)",
        **{"projection-year": 2027, "last-modified": "2027-04-15 09:00:00"},
    )
    payload["values"][INDICATOR]["WEOWORLD"].update({"2026": "95.50", "2027": 97})
    result = fetch(payload, now=date(2027, 4, 30))
    assert result["as_of"] == "2026"
    assert result["data"]["ratio_pct_gdp"] == "95.5"
    assert result["data"]["forecast"]["year"] == 2027
    assert result["data"]["vintage"] == "World Economic Outlook (April 2027)"


@pytest.mark.parametrize("other", ["USA", "FADGDWORLD", "WORLD", "WLD"])
def test_missing_exact_world_key_never_falls_back_or_sums_countries(payload, other):
    world = payload["values"][INDICATOR].pop("WEOWORLD")
    payload["values"][INDICATOR][other] = world
    with pytest.raises(LiveSourceError) as exc:
        fetch(payload)
    assert exc.value.code == "invalid_response"


@pytest.mark.parametrize(
    "key,value",
    [
        ("dataset", "GDD"),
        ("unit", "Billions of US dollars"),
        ("label", "General government net debt"),
        ("source", "Global Debt Database (Sep 2025)"),
        ("source", "World Economic Outlook (October 2027)"),
        ("source", "World Economic Outlook (not a date)"),
        ("projection-year", 2027),
        ("projection-year", 2024),
        ("projection-year", 9999),
        ("projection-year", "2026"),
        ("projection-year", True),
        ("projection-year", None),
        ("last-modified", "2026-12-02 12:00:00"),
        ("last-modified", "2026-02-30 12:00:00"),
        ("last-modified", "not supplied correctly"),
        ("last-modified", 12345),
    ],
)
def test_metadata_mismatch_or_invalid_publication_is_rejected(payload, key, value):
    payload["indicators"][INDICATOR][key] = value
    with pytest.raises(LiveSourceError) as exc:
        fetch(payload)
    assert exc.value.code == "invalid_response"


@pytest.mark.parametrize(
    "value",
    [
        "NaN",
        "Infinity",
        float("nan"),
        float("inf"),
        -1,
        0,
        501,
        None,
        True,
        {},
        [],
        "1e-1000000000",
        "9" * 65,
    ],
)
@pytest.mark.parametrize("year", ["2025", "2026"])
def test_invalid_selected_estimate_or_forecast_is_rejected(payload, value, year):
    payload["values"][INDICATOR]["WEOWORLD"][year] = value
    with pytest.raises(LiveSourceError) as exc:
        fetch(payload)
    assert exc.value.code == "invalid_response"


def test_future_vintage_is_not_used_before_its_publication_month(payload):
    with pytest.raises(LiveSourceError):
        fetch(payload, now=date(2026, 9, 30))


def test_missing_optional_update_date_and_projection_are_explicit_none(payload):
    del payload["indicators"][INDICATOR]["last-modified"]
    del payload["values"][INDICATOR]["WEOWORLD"]["2026"]
    result = fetch(payload)
    assert result["source_updated_at"] is None
    assert result["data"]["forecast"] is None
    assert result["as_of"] == "2025"


@pytest.mark.parametrize(
    "bad", [{}, [], None, {"2026": 94.6}, {"2025.0": 94}, {"1899": 94}]
)
def test_malformed_or_future_only_world_series_is_rejected(payload, bad):
    payload["values"][INDICATOR]["WEOWORLD"] = bad
    with pytest.raises(LiveSourceError):
        fetch(payload)


def test_missing_newest_past_year_stays_honest_about_older_reference_year(payload):
    del payload["values"][INDICATOR]["WEOWORLD"]["2025"]
    assert fetch(payload)["as_of"] == "2024"


@pytest.mark.parametrize("section", ["indicators", "values"])
def test_missing_series_identity_never_reads_another_indicator(payload, section):
    payload[section]["GG_DEBT_GDP"] = payload[section].pop(INDICATOR)
    with pytest.raises(LiveSourceError):
        fetch(payload)


def test_fetch_does_not_mutate_provider_payload(payload):
    original = deepcopy(payload)
    fetch(payload)
    assert payload == original


def test_http_failure_is_safe_and_not_retried(payload):
    calls = []

    def unavailable(request):
        calls.append(request)
        return httpx.Response(503, text="Internal upstream detail")

    with httpx.Client(transport=httpx.MockTransport(unavailable)) as client:
        with pytest.raises(LiveSourceError) as exc:
            fetch_world_debt(client=client, now=NOW)
    assert len(calls) == 1
    assert exc.value.code == "unavailable"
    assert "Internal upstream detail" not in str(exc.value)
    assert "imf.org" not in str(exc.value)


def test_exact_decimal_precision_does_not_become_a_dollar_total(payload):
    payload["values"][INDICATOR]["WEOWORLD"]["2025"] = "94.01230"
    data = fetch(payload)["data"]
    assert data["ratio_pct_gdp"] == "94.0123"
    assert "usd" not in data and "total" not in data
