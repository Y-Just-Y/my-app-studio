"""Reviewed public minutes support speaker names only for the matching event."""

from hashlib import sha256
import json

import pytest

from app import civic_meeting_speakers, civic_store

MEETING_ID = "newark-meeting-302234"


def _meeting(database, day="2026-11-16"):
    civic_store.upsert_documents(
        database,
        [
            {
                "source_id": MEETING_ID,
                "title": "Saved council meeting",
                "heading": "Meeting",
                "url": "https://newark.legistar.com/MeetingDetail.aspx",
                "text": "The agenda lists Alice Agenda-Roster.",
                "fetched_at": "2026-12-08T18:00:00Z",
                "metadata": {
                    "kind": "meeting",
                    "event_id": 302234,
                    "meeting_date": day,
                },
            }
        ],
    )


def test_reviewed_pages_cite_named_speakers_and_reject_changed_meeting(
    tmp_path, monkeypatch
):
    database = tmp_path / "civic.sqlite3"
    _meeting(database)
    reviewed_pdf = b"%PDF-example"
    manifest = json.loads(civic_meeting_speakers._REVIEW.read_text())
    manifest["pdf_sha256"] = sha256(reviewed_pdf).hexdigest()
    path = tmp_path / "review.json"
    path.write_text(json.dumps(manifest))
    monkeypatch.setattr(civic_meeting_speakers, "_REVIEW", path)

    assert civic_meeting_speakers.read(database, MEETING_ID, version=1) is None
    with pytest.raises(ValueError, match="differs from the reviewed copy"):
        civic_meeting_speakers.import_reviewed_minutes(database, b"%PDF-wrong")
    assert civic_meeting_speakers.import_reviewed_minutes(database, reviewed_pdf) == {
        "inserted": 2,
        "updated": 0,
        "unchanged": 0,
    }

    result = civic_meeting_speakers.read(database, MEETING_ID, version=1)
    assert result["partial"] and len(result["speakers"]) == 8
    assert "Eric S. Pennington" in result["speakers"]
    assert "Kecia Daniels" in result["speakers"]
    assert "Alice Agenda-Roster" not in result["speakers"]
    assert {row["chunk_id"] for row in result["source_passages"]} == {
        "newark-speakers-302234-p5-v1-001",
        "newark-speakers-302234-p9-v1-001",
    }
    assert civic_meeting_speakers.read(database, MEETING_ID, version=2) is None
    _meeting(database, day="2026-11-17")
    assert civic_meeting_speakers.read(database, MEETING_ID, version=1) is None
    assert civic_meeting_speakers.read(database, MEETING_ID, version=2) is None
