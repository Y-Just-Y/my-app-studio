"""Exercise the public-page monitor separately from the council records API."""

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

import civic_live_refresh
from app import civic_legistar_status as monitor
from app import civic_live

CALENDAR = b"<html><title>City of Newark - Calendar</title></html>"


def respond(monkeypatch, response):
    calls = []

    def stream(method, url, **kwargs):
        assert method == "GET" and url == monitor.CALENDAR_URL
        assert kwargs["follow_redirects"] is False and kwargs["timeout"] <= 10
        calls.append(url)
        if isinstance(response, Exception):
            raise response
        return nullcontext(response)

    monkeypatch.setattr(monitor.httpx, "stream", stream)
    return calls


@pytest.mark.parametrize(
    ("code", "body", "expected"),
    [
        (200, CALENDAR, "available"),
        (200, b"<title>Access denied</title>", "unverified"),
        (200, b"<title>Legistar calendar</title>", "unverified"),
        (200, b"<title>City of Newark - Calendar Unavailable</title>", "unverified"),
        (302, b"", "unverified"),
        (403, b"", "restricted"),
        (429, b"", "restricted"),
        (404, b"", "unavailable"),
        (503, b"", "unavailable"),
    ],
)
def test_worker_classifies_only_the_public_calendar(
    tmp_path, monkeypatch, code, body, expected
):
    path = tmp_path / "civic.sqlite3"
    calls = respond(
        monkeypatch,
        httpx.Response(code, headers={"Content-Type": "text/html"}, content=body),
    )
    monitor.refresh(path)
    monitor.refresh(path)
    now = datetime.now(timezone.utc)
    one = civic_live.snapshot(path, now=now)
    status = one["legistar_status"]
    assert status["status"] == expected and status["label"] and status["detail"]
    assert status["url"] == monitor.CALENDAR_URL
    assert datetime.fromisoformat(status["checked_at"]) <= now
    assert one["sources"]["council"]["status"] == "unavailable"
    later = civic_live.snapshot(
        path, now=now + monitor.FRESH_FOR + timedelta(seconds=1)
    )
    assert later["legistar_status"]["status"] == "overdue"
    assert later["legistar_status"]["checked_at"] == status["checked_at"]
    assert one["revision"] != later["revision"]
    assert calls == [monitor.CALENDAR_URL]


def test_failed_connection_replaces_previous_available_result(tmp_path, monkeypatch):
    database = tmp_path / "civic.sqlite3"
    cache = tmp_path / "civic-legistar-status.json"
    checked = datetime.now(timezone.utc) - timedelta(minutes=8)
    cache.write_text(
        json.dumps({"outcome": "calendar", "checked_at": checked.isoformat()})
    )
    assert monitor.read(database, datetime.now(timezone.utc))["status"] == "available"
    respond(monkeypatch, httpx.ReadTimeout("upstream timeout"))
    monitor.refresh(database)
    result = monitor.read(database, datetime.now(timezone.utc))
    assert result["status"] == "unavailable"
    assert result["checked_at"] != checked.isoformat()
    assert "upstream timeout" not in result["detail"]


def test_challenge_and_oversized_response_never_report_calendar_up():
    challenge = httpx.Response(
        200,
        headers={"Content-Type": "text/html", "cf-mitigated": "challenge"},
        content=CALENDAR,
    )
    assert monitor._observation(challenge) == "challenge"
    too_late = httpx.Response(
        200,
        headers={"Content-Type": "text/html"},
        content=b" " * monitor.MAX_BYTES + CALENDAR,
    )
    assert monitor._observation(too_late) == "unexpected"


def test_public_reads_ignore_corrupt_or_missing_cache_without_writing(
    tmp_path, monkeypatch
):
    database = tmp_path / "civic.sqlite3"
    monkeypatch.setattr(
        monitor, "_probe", lambda: pytest.fail("Unexpected upstream check")
    )
    result = monitor.read(database, datetime.now(timezone.utc))
    assert result["status"] == "unverified" and result["checked_at"] is None
    assert not list(tmp_path.iterdir())
    cache = tmp_path / "civic-legistar-status.json"
    stamp = datetime.now(timezone.utc)
    for value in (
        "broken",
        {"checked_at": stamp.isoformat(), "outcome": "private upstream detail"},
        {"checked_at": (stamp + timedelta(hours=1)).isoformat(), "outcome": "calendar"},
    ):
        cache.write_text(json.dumps(value))
        assert monitor.read(database, stamp) == result


def test_cli_checks_public_page_on_normal_worker_tick_only(tmp_path, monkeypatch):
    database = tmp_path / "civic.sqlite3"
    monkeypatch.setattr(
        civic_live, "refresh", lambda *_args, **_kw: {"status": "partial"}
    )
    monkeypatch.setattr(
        civic_live_refresh.civic_landing_webcast, "refresh", lambda _db: None
    )
    calls = []
    monkeypatch.setattr(monitor, "refresh", calls.append)
    assert (
        civic_live_refresh.main(["--database", str(database), "--source", "weather"])
        == 1
    )
    assert not calls
    assert civic_live_refresh.main(["--database", str(database)]) == 1
    assert calls == [database]
