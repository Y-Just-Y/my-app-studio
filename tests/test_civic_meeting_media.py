"""Offline media validation and real SQLite index preservation; no footage fetched."""

from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import sqlite3

import httpx
from jinja2 import Environment, FileSystemLoader, select_autoescape
import pytest

from app import civic_etl, civic_meeting_media as media, civic_store, civic_vectors

ROOT = Path(__file__).resolve().parents[1]
AGENDA_URL = (
    "https://legistar1.granicus.com/Newark/meetings/2026/11/"
    "302232_A_Municipal_Council_26-11-05_Meeting_Agenda.pdf"
)
SYNTHETIC_YOUTUBE = "https://youtu.be/aB3dE5gH7_j"
CURATED_URL = (
    "https://newark.granicus.com/MediaPlayer.php?view_id=2&clip_id=813&meta_id=722902"
)


def _source(**presentation):
    return {
        "source_id": "newark-meeting-302232",
        "fetched_at": "2026-12-02T05:00:00+00:00",
        "metadata": {
            "kind": "meeting",
            "meeting_date": "2026-11-05",
            "meeting_time": "12:30 PM",
            "presentation": presentation,
        },
    }


def _event():
    return json.loads((ROOT / "tests/fixtures/civic/meetings.json").read_text())[0]


def _imported_document(event):
    """Use the actual bounded importer with three controlled official responses."""
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.host == "newark.legistar.com":
            return httpx.Response(200, text="Official page fixture")
        assert request.url.host == "webapi.legistar.com"
        return httpx.Response(
            200, json=[] if request.url.path.endswith("eventitems") else [event]
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        documents = civic_etl.fetch_documents(date(2026, 11, 10), client=client)
    assert len(requests) == 3
    return documents[0]


def _render(value):
    environment = Environment(
        loader=FileSystemLoader(ROOT / "app/templates"),
        autoescape=select_autoescape(["html"]),
    )
    return environment.get_template("meeting_media.html").render(media=value)


def test_importer_keeps_only_safe_optional_presentation_without_extra_fetches():
    """Public visibility and an absent video path cannot invent a recording."""
    event = {
        **_event(),
        "EventAgendaFile": AGENDA_URL,
        "EventMinutesFile": None,
        "EventMinutesStatusName": "Draft",
        "EventComment": "REGULAR MEETING",
        "EventVideoStatus": "Public",
        "EventVideoPath": None,
        "UnrelatedPrivateValue": "never-copy-this-value",
    }
    document = _imported_document(event)
    saved = document["metadata"]["presentation"]
    assert saved == {
        "agenda_url": AGENDA_URL,
        "minutes_url": None,
        "minutes_status": "Draft",
        "comment": "REGULAR MEETING",
        "video_url": None,
        "video_visibility": "Public",
    }
    assert "never-copy" not in json.dumps(saved)
    result = media.for_source(document)
    assert result["video"] is None
    assert result["documents"] == [{"label": "Official agenda file", "url": AGENDA_URL}]
    assert result["message"] == media.MISSING_RECORDING
    assert media.MISSING_RECORDING in _render(result)
    assert "No verified video player is saved for this record yet" in _render(result)
    assert "iframe" not in _render(result)


@pytest.mark.parametrize(
    "address,expected",
    [
        (
            "https://newark.granicus.com/MediaPlayer.php?view_id=2&clip_id=999999",
            "https://newark.granicus.com/MediaPlayer.php?view_id=2&clip_id=999999"
            "&autostart=0&embed=1",
        ),
        (
            "https://newark.granicus.com/player/clip/999999",
            "https://newark.granicus.com/player/clip/999999",
        ),
        (SYNTHETIC_YOUTUBE, "https://www.youtube-nocookie.com/embed/aB3dE5gH7_j"),
        (
            "https://www.youtube.com/watch?v=aB3dE5gH7_j",
            "https://www.youtube-nocookie.com/embed/aB3dE5gH7_j",
        ),
    ],
)
def test_public_supported_video_normalizes_to_one_bounded_provider(address, expected):
    """Synthetic URL shapes test the allowlist, not footage availability/playback."""
    result = media.for_source(_source(video_url=address, video_visibility="Public"))
    assert result["video"]["embed_url"] == expected
    assert result["link_origin"] == "official_api"
    assert result["link_checked_at"] is None
    assert "<iframe" not in _render(result)


@pytest.mark.parametrize(
    "address",
    [
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "file:///private/account.sqlite3",
        "http://127.0.0.1/private",
        "https://127.0.0.1/private",
        "https://user:password@newark.granicus.com/player/clip/813",
        "https://newark.granicus.com.evil.test/player/clip/813",
        "https://newark.granicus.com:8443/player/clip/813",
        "https://newark.granicus.com/player/clip/813#script",
        "https://newark.granicus.com/MediaPlayer.php?view_id=2",
        "https://newark.granicus.com/MediaPlayer.php?clip_id=813&clip_id=900",
        "https://newark.granicus.com/MediaPlayer.php?clip_id=813&starttime=undefined",
        "https://newark.granicus.com/MediaPlayer.php?clip_id=813&autostart=1",
        "https://newark.granicus.com/MediaPlayer.php?clip_id=813&token=private",
        "https://newark.granicus.com/%2e%2e/player/clip/813",
        "https://www.youtube.com/watch?v=aB3dE5gH7_j&key=private",
        "https://www.youtube.com/embed/aB3dE5gH7_j",
        "https://www.youtube-nocookie.com/anything",
    ],
)
def test_untrusted_or_private_video_url_never_reaches_player_or_link(address):
    """Arbitrary protocols, hosts, credentials and extra controls are refused."""
    result = media.for_source(_source(video_url=address, video_visibility="Public"))
    assert result["video"] is None
    assert address not in _render(result)


@pytest.mark.parametrize(
    "visibility", [None, "Private", "Unlisted", 1, {"bad": "Public"}]
)
def test_visibility_is_required_for_unreviewed_api_video(visibility):
    """Only public API visibility can authorize an uncurated recording."""
    result = media.for_source(
        _source(video_url=SYNTHETIC_YOUTUBE, video_visibility=visibility)
    )
    assert result["video"] is None


@pytest.mark.parametrize(
    "address",
    [
        "https://legistar1.granicus.com/OtherCity/meetings/agenda.pdf",
        "https://legistar1.granicus.com/Newark/../private.pdf",
        "https://legistar1.granicus.com/Newark/%2e%2e/private.pdf",
        "https://legistar1.granicus.com/Newark/agenda.pdf?secret=private",
        "https://legistar1.granicus.com/Newark/private.html",
        "https://newarknj.gov/private-admin",
        "https://newarknj.gov/DocumentCenter/View/1/Agenda?key=private",
        "https://newark.legistar.com/View.ashx?M=A&ID=1&GUID=%0aunsafe",
    ],
)
def test_documents_refuse_wrong_city_paths_credentials_and_tracking(address):
    """A known publisher alone cannot authorize private or unrelated paths."""
    result = media.for_source(_source(agenda_url=address, minutes_url=address))
    assert result["documents"] == []


def test_curated_archive_match_requires_exact_source_date_and_time():
    """One reviewed archive association cannot spread to other records."""
    source = _source()
    source.update(source_id="newark-meeting-302235")
    source["metadata"].update(meeting_date="2026-11-24", meeting_time=" 6:30  PM ")
    result = media.for_source(source)
    assert result["link_origin"] == "reviewed_archive"
    assert result["link_checked_at"] == "2026-12-02"
    assert result["video"]["url"] == CURATED_URL
    assert result["video"]["embed_url"].endswith(
        "?view_id=2&clip_id=813&autostart=0&embed=1"
    )
    assert result["fetched_at"] == source["fetched_at"]
    assert "not supplied by the Legistar video field" in _render(result)
    for field, value in (
        ("source_id", "newark-meeting-302232"),
        ("meeting_date", "2026-11-23"),
        ("meeting_time", "12:30 PM"),
    ):
        changed = deepcopy(source)
        (changed if field == "source_id" else changed["metadata"])[field] = value
        assert media.for_source(changed)["video"] is None
    source["metadata"]["presentation"]["video_visibility"] = "Private"
    assert media.for_source(source)["video"] is None


def test_corrupt_saved_metadata_is_revalidated_and_unknown_fields_stay_private():
    """Saved data is reduced to known public display fields at render time."""
    source = _source(
        agenda_url="https://private.invalid/secret",
        video_visibility="Public",
        video_url="javascript:steal()",
        embed_url="https://private.invalid/secret",
        account_id="private-canary",
        comment="<img src=x onerror=steal()>Regular & special",
    )
    source["fetched_at"] = "<script>steal()</script>"
    result = media.for_source(source)
    markup = _render(result)
    assert result["fetched_at"] is None
    assert "Regular &amp; special" in markup
    assert all(
        value not in markup
        for value in (
            "private-canary",
            "<img",
            "<script",
            "javascript:",
            "private.invalid",
        )
    )
    for invalid in (None, {}, {"metadata": []}, {"metadata": {"kind": "agenda_item"}}):
        assert media.for_source(invalid) is None


def test_profile_validation_never_reads_database_network_or_configuration(monkeypatch):
    """Decisions use one supplied row plus preloaded public configuration."""

    def forbidden(*_args, **_kwargs):
        pytest.fail("A profile cannot fetch or reread database/configuration")

    monkeypatch.setattr(sqlite3, "connect", forbidden)
    monkeypatch.setattr(httpx.Client, "send", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    assert media.for_source(_source())["video"] is None


def _mapping(database):
    with sqlite3.connect(database) as connection:
        return connection.execute(
            "SELECT * FROM civic_vector_chunks ORDER BY id"
        ).fetchall()


def test_presentation_only_refresh_preserves_source_chunks_and_vector_mapping(tmp_path):
    """Numeric vectors exercise index preservation, not semantic model quality."""
    path = tmp_path / "civic.sqlite3"
    document = _imported_document(_event())
    document["metadata"].pop("presentation")  # Simulate the existing pre-media store.
    civic_store.upsert_documents(path, [document])
    civic_vectors.index_chunks(
        path,
        lambda texts: [[1.0, 0.0, 0.0] for _ in texts],
        "offline-media-fixture",
        dimensions=3,
    )
    original = civic_store.list_chunks(path)[0]
    mapping = _mapping(path)
    document["metadata"]["presentation"] = media.presentation_metadata(
        {"EventAgendaFile": AGENDA_URL, "EventMinutesStatusName": "Draft"}
    )
    document["fetched_at"] = "2026-12-02T12:00:00+00:00"
    assert civic_store.upsert_documents(path, [document])["unchanged"] == 1
    current = civic_store.list_chunks(path)[0]
    assert (current["chunk_id"], current["source_hash"], current["version"]) == (
        original["chunk_id"],
        original["source_hash"],
        original["version"],
    )
    assert current["metadata"]["presentation"]["agenda_url"] == AGENDA_URL
    assert current["fetched_at"] == document["fetched_at"]
    assert _mapping(path) == mapping
    assert (
        civic_vectors.search_vectors(path, [1.0, 0.0, 0.0], "offline-media-fixture")[0][
            "chunk_id"
        ]
        == original["chunk_id"]
    )
    document["metadata"]["meeting_time"] = "1:00 PM"
    assert civic_store.upsert_documents(path, [document])["updated"] == 1
    assert civic_store.list_chunks(path)[0]["version"] == 2
    assert _mapping(path) == []
    assert (
        civic_vectors.search_vectors(path, [1.0, 0.0, 0.0], "offline-media-fixture")
        == []
    )
