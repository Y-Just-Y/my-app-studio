"""Read reviewed speaker evidence from the same current public meeting."""

from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

from app import civic_store
from app.civic_refresh import writer_lock

_MEETING_ID = re.compile(r"newark-meeting-([1-9][0-9]{0,12})")
_MAX_PAGES = 8
_MAX_SPEAKERS = 16
_REVIEW = Path(__file__).resolve().parent / "data" / "newark-nov16-speakers.json"


def _meeting(connection, identifier, version, event):
    row = civic_store.source_row(
        connection.execute(
            "SELECT source_id, version, metadata FROM civic_sources WHERE source_id=?",
            (identifier,),
        ).fetchone()
    )
    if row is None or row["version"] != version:
        return None
    if row["metadata"].get("kind") != "meeting":
        return None
    value = row["metadata"].get("meeting_date")
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return day if row["metadata"].get("event_id") == event else None


def _minutes_page_matches(row, identifier, event, day):
    metadata = row["metadata"]
    if (
        metadata.get("kind") != "meeting_speakers"
        or metadata.get("meeting_source_id") != identifier
        or metadata.get("event_id") != event
        or metadata.get("meeting_date") != day.isoformat()
    ):
        return False
    page = metadata.get("minutes_page")
    if (
        not isinstance(page, int)
        or isinstance(page, bool)
        or not 1 <= page <= 9999
        or row["source_id"] != f"newark-speakers-{event}-p{page}"
        or not civic_store.official_source_url(row["url"])
    ):
        return False
    url = urlsplit(row["url"])
    return (
        url.hostname == "legistar1.granicus.com"
        and any(
            url.path.startswith(f"/Newark/meetings/{day.year}/{month}/{event}_M_")
            for month in (str(day.month), f"{day.month:02d}")
        )
        and url.fragment == f"page={page}"
    )


def _evidence(connection, identifier, event, day):
    candidates = connection.execute(
        """
        SELECT source_id FROM civic_sources
        WHERE source_id LIKE ?
          AND json_extract(metadata, '$.kind') = 'meeting_speakers'
        ORDER BY json_extract(metadata, '$.minutes_page'), source_id LIMIT ?
        """,
        (f"newark-speakers-{event}-p%", _MAX_PAGES),
    )
    rows = civic_store.context_chunks(
        connection, [row["source_id"] for row in candidates]
    )
    speakers, passages = [], []
    for row in rows:
        if not _minutes_page_matches(row, identifier, event, day):
            continue
        names = row["metadata"].get("speaker_names")
        if not isinstance(names, list) or not 1 <= len(names) <= _MAX_SPEAKERS:
            continue
        labels = [
            name
            for name in names
            if isinstance(name, str) and 1 <= len(name) <= 90 and name in row["text"]
        ]
        if labels:
            speakers.extend(labels)
            passages.append(row)
    if speakers:
        return {
            "speakers": list(dict.fromkeys(speakers))[:_MAX_SPEAKERS],
            "source_passages": passages,
            "partial": True,
        }
    return None


def read(database, meeting_source_id, *, version):
    """Names come only from reviewed passages that explicitly document speaking."""
    match = (
        _MEETING_ID.fullmatch(meeting_source_id)
        if isinstance(meeting_source_id, str)
        else None
    )
    if not match or not isinstance(version, int) or isinstance(version, bool):
        return None
    event = int(match[1])
    try:
        with civic_store.read_snapshot(database) as connection:
            if connection is None:
                return None
            day = _meeting(connection, meeting_source_id, version, event)
            return _evidence(connection, meeting_source_id, event, day) if day else None
    except (sqlite3.Error, OSError):
        return None


def import_reviewed_minutes(database, pdf):
    """Index the independently checked pages only after verifying the original PDF."""
    review = json.loads(_REVIEW.read_text(encoding="utf-8"))
    if hashlib.sha256(pdf).hexdigest() != review["pdf_sha256"]:
        raise ValueError("The official minutes PDF differs from the reviewed copy.")
    identifier = review["meeting_source_id"]
    day = date.fromisoformat(review["meeting_date"])
    event = review["event_id"]
    fetched_at = datetime.now(timezone.utc).isoformat()
    documents = []
    for page in review["pages"]:
        number = page["page"]
        documents.append(
            {
                "source_id": f"newark-speakers-{event}-p{number}",
                "title": f"Newark speaker evidence · November 16, 2026 · page {number}",
                "url": f'{review["url"]}#page={number}',
                "heading": f"Named speakers in final minutes, PDF page {number}",
                "text": page["text"],
                "fetched_at": fetched_at,
                "metadata": {
                    "kind": "meeting_speakers",
                    "meeting_source_id": identifier,
                    "event_id": event,
                    "meeting_date": day.isoformat(),
                    "minutes_page": number,
                    "speaker_names": page["speaker_names"],
                    "response_sha256": review["pdf_sha256"],
                },
            }
        )
    with writer_lock(database):
        meeting = civic_store.get_source(database, identifier)
        if not meeting or not all(
            _minutes_page_matches(row, identifier, event, day) for row in documents
        ):
            raise ValueError(
                "The saved meeting or reviewed minutes identity is missing."
            )
        with civic_store.read_snapshot(database) as connection:
            if _meeting(connection, identifier, meeting["version"], event) != day:
                raise ValueError("The saved meeting does not match the reviewed date.")
        return civic_store.upsert_documents(database, documents)
