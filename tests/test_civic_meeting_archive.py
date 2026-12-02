"""Offline exact-identity recording discovery and nightly persistence boundaries."""

from copy import deepcopy
from datetime import date
from html import escape
import json
import sqlite3

import httpx
import pytest

from app import civic_documents, civic_etl, civic_meeting_archive as archive
from app import civic_meeting_media, civic_refresh, civic_store, civic_vectors

DAY = date(2026, 12, 2)
CHECKED = "2026-12-02T12:00:00+00:00"
LATER = "2026-12-03T12:00:00+00:00"
TITLE = "Municipal Council on 2026-11-24 6:30 PM - REGULAR MEETING - Nov 24, 2026"
CLIP = "https://newark.granicus.com/MediaPlayer.php?view_id=2&clip_id=813"


def _feed(rows=None, *, title=archive.FEED_TITLE, source_url=archive.FEED_URL):
    rows = [(TITLE, CLIP)] if rows is None else rows
    items = "".join(
        f"<item><title>{escape(name)}</title><link>{escape(url)}</link></item>"
        for name, url in rows
    )
    return (
        '<rss version="2.0"><channel><title>' + escape(title) + "</title>"
        "<gran:sourceURL>" + escape(source_url) + "</gran:sourceURL>"
        "<link>"
        + escape(archive.PUBLISHER_URL)
        + "</link>"
        + items
        + "</channel></rss>"
    ).encode()


def _client(raw=None, *, status=200):
    def respond(request):
        assert str(request.url) == archive.FEED_URL
        return httpx.Response(
            status,
            content=_feed() if raw is None else raw,
            headers=(
                {"Location": "https://private.invalid/no-follow"}
                if status == 302
                else {}
            ),
        )

    return httpx.Client(transport=httpx.MockTransport(respond))


def _document(identifier=302235, *, meeting_date="2026-11-24", meeting_time="6:30 PM"):
    return {
        "source_id": f"newark-meeting-{identifier}",
        "title": "Controlled saved council meeting",
        "url": f"https://webapi.legistar.com/v1/newark/events/{identifier}",
        "heading": "Meeting schedule",
        "text": f"Scheduled {meeting_date} at {meeting_time}, Council Chamber.",
        "fetched_at": "2026-11-24T12:00:00+00:00",
        "source_updated_at": None,
        "metadata": {
            "kind": "meeting",
            "event_id": identifier,
            "body": "Municipal Council",
            "meeting_date": meeting_date,
            "meeting_time": meeting_time,
            "presentation": {"video_url": None, "video_visibility": "Public"},
        },
    }


def _refresh(database, raw=None, *, status=200, checked=CHECKED):
    with _client(raw, status=status) as client:
        with civic_refresh.writer_lock(database):
            return archive.refresh_recordings(
                database, DAY, client=client, checked_at=checked
            )


def _saved(database, identifier=302235):
    return civic_store.get_source(database, f"newark-meeting-{identifier}")


def test_explicit_official_feed_identifies_real_clip_without_curated_lookup(tmp_path):
    """The fixture mirrors independently verified public RSS fields, not playback."""
    database = tmp_path / "civic.sqlite3"
    civic_store.upsert_documents(database, [_document()])
    before = civic_store.list_chunks(database)[0]
    result = _refresh(database)
    assert result["status"] == "ok" and result["matched"] == 1
    saved = _saved(database)
    assert archive.saved_recording(saved) == {"url": CLIP, "checked_at": CHECKED}
    rendered = civic_meeting_media.for_source(saved)
    assert rendered["link_origin"] == "automatic_archive"
    assert rendered["video"]["url"] == CLIP
    assert rendered["archive_check"]["status"] == "matched"
    after = civic_store.list_chunks(database)[0]
    assert (
        after["chunk_id"],
        after["content_hash"],
        after["source_hash"],
        after["version"],
        after["fetched_at"],
    ) == (
        before["chunk_id"],
        before["content_hash"],
        before["source_hash"],
        before["version"],
        before["fetched_at"],
    )


@pytest.mark.parametrize(
    "title",
    [
        TITLE.replace("Municipal Council", "Planning Board"),
        TITLE.replace("6:30 PM", "12:30 PM"),
        TITLE.replace("2026-11-24", "2026-11-23"),
        TITLE.replace("Nov 24, 2026", "Nov 23, 2026"),
        TITLE.replace("REGULAR MEETING", "REGULAR MEETING - GRANICUS TEST"),
        "Unrelated meeting " + TITLE,
        TITLE + " unexpected suffix",
    ],
)
def test_malformed_or_mismatched_meeting_titles_do_not_associate(tmp_path, title):
    """Both dates, body and schedule must agree; test/malformed titles are excluded."""
    database = tmp_path / "civic.sqlite3"
    civic_store.upsert_documents(database, [_document(999999)])
    result = _refresh(database, _feed([(title, CLIP)]))
    assert result["matched"] == 0
    assert archive.saved_recording(_saved(database, 999999)) is None
    assert (
        _saved(database, 999999)["metadata"]["presentation"]["archive_check"]["status"]
        == "not_found"
    )


def test_two_different_clips_with_same_exact_schedule_are_ambiguous(tmp_path):
    """Previously linked automatic footage is removed when the match is ambiguous."""
    database = tmp_path / "civic.sqlite3"
    civic_store.upsert_documents(database, [_document(999999)])
    _refresh(database)
    result = _refresh(
        database,
        _feed([(TITLE, CLIP), (TITLE, CLIP.replace("813", "814"))]),
        checked=LATER,
    )
    assert result["ambiguous"] == 1 and result["matched"] == 0
    assert archive.saved_recording(_saved(database, 999999)) is None
    assert (
        "No automatic association"
        in archive.public_check(_saved(database, 999999))["message"]
    )


def test_two_saved_meetings_with_same_schedule_are_not_disambiguated_by_guessing(
    tmp_path,
):
    """One schedule cannot distinguish two separate saved meeting events."""
    database = tmp_path / "civic.sqlite3"
    civic_store.upsert_documents(database, [_document(999998), _document(999999)])
    result = _refresh(database)
    assert result["ambiguous"] == 2 and result["matched"] == 0
    assert archive.saved_recording(_saved(database, 999998)) is None
    assert archive.saved_recording(_saved(database, 999999)) is None


@pytest.mark.parametrize("status", [302, 403, 429, 503])
def test_transport_failure_keeps_validated_link_and_original_success_time(
    tmp_path, status
):
    """No redirect/retry is followed and an outage cannot erase a validated link."""
    database = tmp_path / "civic.sqlite3"
    civic_store.upsert_documents(database, [_document()])
    _refresh(database)
    result = _refresh(database, status=status, checked=LATER)
    assert result["status"] == "error" and result["error_code"] == "unavailable"
    saved = _saved(database)
    assert archive.saved_recording(saved)["checked_at"] == CHECKED
    assert archive.public_check(saved)["checked_at"] == LATER
    assert archive.public_check(saved)["status"] == "error"


@pytest.mark.parametrize(
    "raw",
    [
        b"<!DOCTYPE rss [<!ENTITY x SYSTEM 'file:///private/key'>]><rss>&x;</rss>",
        b"not an official feed",
        _feed(source_url="https://private.invalid/feed"),
        _feed(title="Another City's Videos Feed"),
        _feed([(TITLE, CLIP)] * (archive.MAX_ROWS + 1)),
        b"x" * (archive.MAX_BYTES + 1),
        _feed().replace(b"</rss>", b""),
    ],
)
def test_invalid_or_oversized_feed_cannot_replace_previous_association(tmp_path, raw):
    """Unsafe XML, wrong source identity and oversized responses fail closed."""
    database = tmp_path / "civic.sqlite3"
    civic_store.upsert_documents(database, [_document()])
    _refresh(database)
    result = _refresh(database, raw, checked=LATER)
    assert result["status"] == "error" and result["error_code"] == "invalid_response"
    assert archive.saved_recording(_saved(database))["url"] == CLIP


def test_recent_historical_sources_only_and_no_eligible_sources_make_no_request(
    tmp_path,
):
    """Only selected meetings in the rolling ninety days are revisited."""
    database = tmp_path / "civic.sqlite3"
    civic_store.upsert_documents(
        database,
        [
            _document(1, meeting_date="2026-01-01"),
            _document(2, meeting_date="2026-12-05"),
        ],
    )
    calls = []
    with httpx.Client(transport=httpx.MockTransport(calls.append)) as client:
        result = archive.refresh_recordings(database, DAY, client=client)
    assert result["status"] == "not_run" and not calls
    missing = tmp_path / "missing.sqlite3"
    assert archive.refresh_recordings(missing, DAY)["status"] == "not_run"
    assert not missing.exists()


def test_nightly_then_hourly_api_import_preserves_only_derived_checks_and_vectors(
    tmp_path,
):
    """Refreshes retain archive proof; private flags and core changes win."""
    database = tmp_path / "civic.sqlite3"
    document = _document()
    civic_store.upsert_documents(database, [document])
    civic_vectors.index_chunks(
        database,
        lambda texts: [[1.0, 0.0] for _ in texts],
        "archive-fixture-only",
        dimensions=2,
    )
    _refresh(database)
    source = _saved(database)
    source["metadata"]["presentation"]["do_not_retain"] = "arbitrary-old-value"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE civic_sources SET metadata=?", (json.dumps(source["metadata"]),)
        )
        vectors_before = connection.execute(
            "SELECT * FROM civic_vector_chunks"
        ).fetchall()
    hourly = deepcopy(document)
    hourly["fetched_at"] = LATER
    assert civic_store.upsert_documents(database, [hourly])["unchanged"] == 1
    saved = _saved(database)
    assert archive.saved_recording(saved)["url"] == CLIP
    assert "do_not_retain" not in saved["metadata"]["presentation"]
    with sqlite3.connect(database) as connection:
        assert (
            connection.execute("SELECT * FROM civic_vector_chunks").fetchall()
            == vectors_before
        )
    hourly["metadata"]["presentation"]["video_visibility"] = "Private"
    civic_store.upsert_documents(database, [hourly])
    assert civic_meeting_media.for_source(_saved(database))["video"] is None
    hourly["metadata"]["meeting_time"] = "12:30 PM"
    assert civic_store.upsert_documents(database, [hourly])["updated"] == 1
    assert "archive_recording" not in _saved(database)["metadata"]["presentation"]


def test_nightly_receipt_reports_recordings_separately_and_protects_private_files(
    tmp_path, monkeypatch
):
    """Nightly recording checks cannot touch accounts, drafts or limits."""
    database = tmp_path / "civic.sqlite3"
    old = _document()
    civic_store.upsert_documents(database, [old])
    monkeypatch.setattr(civic_etl, "fetch_documents", lambda *_a, **_k: [])
    monkeypatch.setattr(civic_documents, "fetch_documents", lambda **_k: [])
    preserved = []
    for name in ("accounts.sqlite3", "briefings.sqlite3", "civic-limits.sqlite3"):
        path = tmp_path / name
        path.write_bytes(b"private opaque canary")
        preserved.append((path, path.stat().st_mtime_ns, path.read_bytes()))
    monkeypatch.setattr(
        archive, "fetch_archive", lambda **_kwargs: archive.parse_feed(_feed())
    )
    result = civic_refresh.run_refresh(database, DAY)
    recording = result["sources"]["recordings"]
    assert result["status"] == "ok" and recording["matched"] == 1
    assert recording["url"] == archive.FEED_URL
    assert recording["status"] == "ok" and recording["last_success_at"]
    assert result["load"] == {"inserted": 0, "updated": 0, "unchanged": 0}
    assert civic_refresh.refresh_status(database) == result
    for path, modified, contents in preserved:
        assert path.stat().st_mtime_ns == modified and path.read_bytes() == contents
