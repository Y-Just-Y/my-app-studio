"""Current bounded council coverage and a source-backed next-meeting selection."""

from datetime import date, datetime, timedelta
import re
import sqlite3
from zoneinfo import ZoneInfo

from app import civic_etl, civic_store
from app.civic_live_http import LiveSourceError

NY = ZoneInfo("America/New_York")


def _now(value):
    if value is None:
        return datetime.now(NY)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise LiveSourceError("invalid_response")
    return value.astimezone(NY)


def fetch_council(database, *, client=None, now=None):
    """The caller holds the writer lock; both complete feeds precede one commit."""
    day = _now(now).date()
    try:
        recent = civic_etl.fetch_documents(day, limit=5, client=client)
        upcoming = civic_etl.fetch_upcoming_documents(day, limit=3, client=client)
        # Today's meeting can legitimately appear in both inclusive feeds.
        combined = {row["source_id"]: row for row in recent + upcoming}
        load = civic_store.upsert_documents(database, list(combined.values()))
    except civic_etl.CivicImportError:
        raise LiveSourceError("unavailable") from None
    except (OSError, sqlite3.Error):
        raise LiveSourceError("unavailable") from None
    except (KeyError, TypeError, ValueError):
        raise LiveSourceError("invalid_response") from None
    return {
        "as_of": day.isoformat(),
        "source_updated_at": None,
        "source_url": civic_etl.CITY_CLERK_URL,
        "data": {
            "recent_ids": [
                row["source_id"]
                for row in recent
                if row["metadata"]["kind"] == "meeting"
            ],
            "upcoming_ids": [
                row["source_id"]
                for row in upcoming
                if row["metadata"]["kind"] == "meeting"
            ],
            "agenda_ids": [
                identifier
                for identifier, row in combined.items()
                if row["metadata"]["kind"] == "agenda_item"
            ],
            "window_start": day.isoformat(),
            "window_end": (day + timedelta(days=90)).isoformat(),
            "load": load,
        },
    }


def _active_documents(database, source_data):
    if source_data is None:
        documents = civic_store.snapshot(database, limit=50)["documents"]
        return documents, {row["source_id"] for row in documents}
    identifiers = []
    for key in ("recent_ids", "upcoming_ids", "agenda_ids"):
        values = source_data.get(key, [])
        if not isinstance(values, list) or len(values) > 12:
            raise LiveSourceError("invalid_response")
        if any(
            not isinstance(value, str)
            or not re.fullmatch(r"[a-zA-Z0-9._-]{1,100}", value)
            for value in values
        ):
            raise LiveSourceError("invalid_response")
        identifiers.extend(values)
    documents = [
        civic_store.get_source(database, identifier)
        for identifier in dict.fromkeys(identifiers)
    ]
    return [row for row in documents if row is not None], set(
        source_data.get("upcoming_ids", [])
    )


def canceled(metadata):
    """Recognize explicit cancellation markers in public meeting metadata."""
    comment = (metadata.get("presentation") or {}).get("comment") or ""
    explicit_notice = re.fullmatch(
        r"(?:(?:pre[- ]?meeting conference|regular meeting|special meeting|meeting)"
        r"\s*(?:[-:]\s*)?(?:is\s+)?)?cancell?ed[.!]?",
        comment.strip(),
        re.I,
    )
    return (
        explicit_notice is not None
        or metadata.get("cancelled") is True
        or metadata.get("canceled") is True
        or any(
            str(metadata.get(key, "")).strip().casefold()
            in {"canceled", "cancelled", "meeting canceled", "meeting cancelled"}
            for key in ("agenda_status", "event_status", "status")
        )
    )


def _next(meetings, upcoming_ids, instant):
    candidates = []
    for meeting in meetings:
        metadata = meeting["metadata"]
        if meeting["source_id"] not in upcoming_ids or canceled(metadata):
            continue
        try:
            day = date.fromisoformat(metadata["meeting_date"])
        except (KeyError, TypeError, ValueError):
            continue
        if not instant.date() <= day <= instant.date() + timedelta(days=90):
            continue
        start = None
        try:
            parsed = datetime.fromisoformat(metadata.get("meeting_starts_at"))
            if (
                parsed.utcoffset() is not None
                and metadata.get("timezone") == "America/New_York"
            ):
                local = parsed.astimezone(NY)
                if local.date() == day and local.utcoffset() == parsed.utcoffset():
                    start = local
        except (TypeError, ValueError):
            pass
        if start is not None and start <= instant:
            continue
        if start is None and day <= instant.date():
            continue
        current = {
            **meeting,
            "metadata": {
                **metadata,
                "meeting_starts_at": start.isoformat() if start else None,
            },
        }
        candidates.append(
            ((day, start is not None, start.isoformat() if start else ""), current)
        )
    return min(candidates, key=lambda item: item[0])[1] if candidates else None


def coverage(database, source_data=None, *, now=None):
    """Read active source IDs only; missing feed entries never imply cancellation."""
    if source_data is not None and not isinstance(source_data, dict):
        raise LiveSourceError("invalid_response")
    instant = _now(now)
    documents, upcoming_ids = _active_documents(database, source_data)
    meetings = [row for row in documents if row["metadata"].get("kind") == "meeting"]
    event_ids = {
        row["metadata"]["event_id"]
        for row in meetings
        if isinstance(row["metadata"].get("event_id"), int)
        and not isinstance(row["metadata"]["event_id"], bool)
        and row["metadata"]["event_id"] > 0
    }
    agenda = [
        row
        for row in documents
        if row["metadata"].get("kind") == "agenda_item"
        and isinstance(row["metadata"].get("event_id"), int)
        and not isinstance(row["metadata"]["event_id"], bool)
        and row["metadata"].get("event_id") in event_ids
    ]
    agenda.sort(
        key=lambda row: (row["metadata"].get("meeting_date", ""), row["source_id"]),
        reverse=True,
    )
    return {
        "agenda_items": agenda[:5],
        "meeting_count": len(meetings),
        "agenda_count": len(agenda),
        "next_meeting": _next(meetings, upcoming_ids, instant),
    }
