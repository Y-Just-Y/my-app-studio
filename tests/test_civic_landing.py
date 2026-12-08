"""Offline landing-page provenance and webcast status checks."""

from datetime import datetime, timedelta, timezone
from html import escape
import json

import httpx
import pytest

from app import civic_landing, civic_landing_webcast, civic_sources, civic_store

NOW = datetime(2026, 12, 8, 15, 7, tzinfo=timezone.utc)
TITLE = "Municipal Council on 2026-12-08 10:00 AM - SPECIAL MEETING"


def _row(title, status):
    return (
        f"<tr><td>{escape(title)}</td>"
        f"<td><a href='/MediaPlayer.php?view_id=2'>{escape(status)}</a></td></tr>"
    )


def _page(*upcoming):
    archived = _row(TITLE, "Watch Live")
    return (
        f'<table id="archived">{archived}</table>'
        '<table id="upcoming"><tr><th>Meeting</th><th>Status</th></tr>'
        + "".join(upcoming)
        + "</table>"
    )


def _write_cache(database, *, checked_at, title):
    path = database.with_name("civic-webcast-status.json")
    path.write_text(
        json.dumps({"checked_at": checked_at.isoformat(), "title": title}),
        encoding="utf-8",
    )
    return path


def _snapshot(*, now=NOW, next_meeting=None, council="ok", weather="unavailable"):
    current = {
        "temperature_f": "41.3",
        "condition": "Cloudy",
        "as_of": "2026-12-08T14:15:00+00:00",
    }
    return {
        "server_now": now.isoformat(),
        "coverage": {"next_meeting": next_meeting},
        "sources": {
            "council": {"status": council},
            "weather": {
                "available": weather != "unavailable",
                "status": weather,
                "data": {"current": current} if weather != "unavailable" else {},
            },
        },
    }


@pytest.mark.parametrize("status", ["Live", "  Watch LIVE  ", "In progress"])
def test_webcast_requires_an_explicit_live_cell_in_upcoming_council_row(status):
    """Recognize the publisher’s explicit live markers for council rows."""
    page = _page(_row("Planning Board", "Live"), _row(TITLE, status))
    assert civic_landing_webcast.live_title(page) == TITLE


def test_webcast_ignores_archived_links_scheduled_start_and_noncouncil_status():
    """Exclude archive media, scheduled rows and unrelated public bodies."""
    page = _page(
        _row("Planning Board on 2026-12-08", "Live Now"),
        _row(TITLE + " (Live webcast)", "10:00 AM"),
        _row(TITLE, "Not live"),
    )
    assert civic_landing_webcast.live_title(page) is None


@pytest.mark.parametrize(
    "markup", ['<table id="archive"></table>', '<table id="upcoming"><tr><td>']
)
def test_webcast_rejects_missing_or_unclosed_upcoming_table(markup):
    """Malformed markup never becomes a conclusive offline check."""
    with pytest.raises(ValueError, match="listing could not be identified"):
        civic_landing_webcast.live_title(markup)


def test_fresh_webcast_is_used_and_rendering_never_fetches(tmp_path, monkeypatch):
    """Use the cached official check without an upstream request at render."""
    database = tmp_path / "civic.sqlite3"
    _write_cache(database, checked_at=NOW - timedelta(minutes=2), title=TITLE)

    def forbidden_fetch():
        raise AssertionError("Landing render requested the official webcast upstream.")

    monkeypatch.setattr(civic_landing_webcast, "_fetch_title", forbidden_fetch)
    meeting = civic_landing.readings(database, _snapshot())["meeting"]
    assert meeting["status"] == "live" and meeting["label"] == TITLE
    assert meeting["url"] == civic_landing_webcast.PUBLISHER
    assert "10:05 AM EST" in meeting["note"]
    assert "time_label" not in meeting


@pytest.mark.parametrize(
    "cache, note",
    [
        ("absent", "Live webcast status is unverified"),
        ("stale", "Live webcast status is unverified"),
        ("future", "Live webcast status is unverified"),
        ("malformed", "Live webcast status is unverified"),
        ("checked_offline", "No live council webcast listed at 10:05 AM EST"),
    ],
)
def test_no_verified_live_uses_dated_calendar_fallback(tmp_path, cache, note):
    """Only a fresh successful check can establish the webcast status."""
    database = tmp_path / "civic.sqlite3"
    if cache != "absent":
        offset = {"stale": -13, "future": 1}.get(cache, -2)
        title = {"checked_offline": None, "malformed": [TITLE]}.get(cache, TITLE)
        _write_cache(database, checked_at=NOW + timedelta(minutes=offset), title=title)
    meeting = civic_landing.readings(database, _snapshot())["meeting"]
    assert meeting["status"] == "scheduled"
    assert meeting["label"] == "Pre-meeting conference"
    assert meeting["time_label"] == "Tuesday, December 15 · 10:00 AM EST"
    assert meeting["calendar_url"] == civic_landing.CALENDAR
    assert "Annual calendar and standard start time" in meeting["note"]
    assert note in meeting["note"] and "watch_label" not in meeting


def test_no_upcoming_calendar_entry_reports_unknown(tmp_path):
    """After the last retained date, defer to the official Clerk schedule."""
    database = tmp_path / "civic.sqlite3"
    later = datetime(2026, 12, 17, 15, tzinfo=timezone.utc)
    meeting = civic_landing.readings(database, _snapshot(now=later))["meeting"]
    assert meeting["status"] == "unknown" and "time_label" not in meeting
    assert meeting["calendar_url"] == civic_landing.CLERK
    assert "No upcoming meeting" in meeting["note"]


def test_current_saved_upcoming_meeting_takes_priority_over_annual_calendar(tmp_path):
    """Prefer a fresh saved listing with its own date, location and link."""
    database = tmp_path / "civic.sqlite3"
    identifier = "newark-meeting-901"
    civic_store.upsert_documents(
        database,
        [
            {
                "source_id": identifier,
                "title": "Controlled special council meeting",
                "heading": "Official saved council listing",
                "text": "The fixture schedules a meeting for December 9 at 2:30 PM.",
                "url": "https://webapi.legistar.com/v1/newark/events/901",
                "fetched_at": NOW.isoformat(),
                "metadata": {
                    "event_id": 901,
                    "kind": "meeting",
                    "location": "Council Chamber",
                    "meeting_date": "2026-12-09",
                    "meeting_starts_at": "2026-12-09T19:30:00+00:00",
                },
            }
        ],
    )
    saved = civic_store.get_source(database, identifier)
    meeting = civic_landing.readings(database, _snapshot(next_meeting=saved))["meeting"]
    assert meeting["status"] == "scheduled"
    assert meeting["time_label"] == "Wednesday, December 9 · 2:30 PM EST"
    assert meeting["location"] == "Council Chamber"
    assert meeting["url"] == f"/sources/records/{identifier}?version=1"
    stale = civic_landing.readings(
        database, _snapshot(next_meeting=saved, council="stale")
    )["meeting"]
    assert "December 15" in stale["time_label"] and "url" not in stale


def test_stale_weather_keeps_the_original_model_reading_timestamp(tmp_path):
    """Distinguish a stale model measurement from the current clock."""
    database = tmp_path / "civic.sqlite3"
    fresh = civic_landing.readings(database, _snapshot(weather="ok"))
    stale = civic_landing.readings(database, _snapshot(weather="stale"))
    assert fresh["weather"]["stale"] is False
    assert stale["weather"] == {
        "temperature": "41.3 °F",
        "condition": "Cloudy",
        "observed_label": "Model reading · Tuesday, December 8 · 9:15 AM EST",
        "stale": True,
        "url": "/sources/feeds/weather",
    }
    assert fresh["revision"] != stale["revision"]
    unavailable = civic_landing.readings(database, _snapshot())["weather"]
    assert unavailable["temperature"] is None and unavailable["observed_label"] is None


def test_spotlights_require_the_exact_current_version_and_ordinal(tmp_path):
    """A matching title or older version cannot substitute for a citation."""
    database = tmp_path / "civic.sqlite3"
    exact, wrong_ordinal, _ = civic_landing.SPOTLIGHTS
    document = {
        "source_id": "newark-agenda-517743",
        "title": "Controlled New Street agreement evidence",
        "heading": "New Street agreement",
        "text": "Controlled evidence for the New Street redevelopment agreement.",
        "url": "https://webapi.legistar.com/v1/newark/eventitems/517743",
        "fetched_at": NOW.isoformat(),
        "metadata": {"kind": "agenda_item"},
    }
    ordinal_fixture = {
        **document,
        "source_id": "newark-agenda-517479",
        "url": "https://webapi.legistar.com/v1/newark/eventitems/517479",
    }
    civic_store.upsert_documents(database, [document, ordinal_fixture])
    assert civic_store.get_chunks(database, [wrong_ordinal[0]]) == []
    spotlights = civic_landing.spotlights(database)
    assert len(spotlights) == 1
    assert spotlights[0]["href"].endswith(f"?version=1&chunk={exact[0]}")
    assert spotlights[0]["source_href"] == exact[-1]
    view = civic_sources.record_view(database, document["source_id"], chunk=exact[0])
    assert view["citation_exact"] and view["passages"][0]["selected"]
    civic_store.upsert_documents(
        database, [{**document, "text": "The original saved citation was superseded."}]
    )
    assert civic_landing.spotlights(database) == []


def test_failed_refresh_preserves_last_dated_webcast_check(tmp_path, monkeypatch):
    """A provider failure keeps the prior observation until it expires."""
    database = tmp_path / "civic.sqlite3"
    now = datetime.now(timezone.utc)
    cache = _write_cache(database, checked_at=now - timedelta(minutes=5), title=TITLE)
    before = cache.read_bytes()
    attempts = []

    def unavailable():
        attempts.append(True)
        raise httpx.ConnectError("Controlled upstream failure")

    monkeypatch.setattr(civic_landing_webcast, "_fetch_title", unavailable)
    civic_landing_webcast.refresh(database)
    assert attempts == [True]
    assert cache.read_bytes() == before
    assert civic_landing_webcast.read(database, now + timedelta(minutes=8)) is None
