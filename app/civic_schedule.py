"""Resolve upcoming Newark council events from saved listings and annual dates."""

from datetime import date, datetime, timedelta
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

from app import civic_annual_schedule_2027, civic_briefings, civic_live_council

NEWARK = ZoneInfo("America/New_York")
CLERK = "https://www.newarknj.gov/166/Office-of-the-City-Clerk"
CALENDAR = (
    "https://www.newarknj.gov/DocumentCenter/View/2682/"
    "2026-Municipal-Council-Meeting-CalendarPDF"
)
RULES = civic_annual_schedule_2027.START_RULES_URL
CALENDARS = {2026: CALENDAR, 2027: civic_annual_schedule_2027.RESOLUTION_URL}
CALENDAR_ID = "newark-council-calendar-2026"
# The Clerk calendar places its last November events on November 24.
ANNUAL_COVERAGE_FROM = date(2026, 11, 25)
DECEMBER_2026 = (
    ("2026-12-01", "pre", "10:00"),
    ("2026-12-02", "regular", "12:30"),
    ("2026-12-08", "special", "10:00"),
    ("2026-12-15", "pre", "10:00"),
    ("2026-12-16", "regular", "18:30"),
)
KINDS = {
    "pre": ("conference", "Pre-meeting conference"),
    "regular": ("regular", "Regular council meeting"),
    "special": ("special", "Special council meeting"),
}
TYPE_LABELS = (
    ("conference", re.compile(r"\bpre[- ]?meeting\b", re.I)),
    ("regular", re.compile(r"\bregular\b", re.I)),
    ("special", re.compile(r"\bspecial\b", re.I)),
    ("conference", re.compile(r"\bconference\b", re.I)),
)


def annual_events():
    """Return the reviewed scheduled dates with their own year-specific citation."""
    events = []
    for day, category, hour in (*DECEMBER_2026, *civic_annual_schedule_2027.DATES):
        start = (
            datetime.fromisoformat(f"{day}T{hour}").replace(tzinfo=NEWARK)
            if hour
            else None
        )
        kind, label = KINDS[category]
        year = int(day[:4])
        events.append(
            {
                "source_id": f"newark-council-calendar-{year}",
                "version": 1,
                "url": CALENDARS[year],
                "label": label,
                "kind": kind,
                "meeting_date": day,
                "meeting_starts_at": start.isoformat() if start else None,
                "meeting_time": start.strftime("%I:%M %p") if start else None,
                "location": (
                    "Council Chamber, City Hall" if kind == "regular" else "City Hall"
                ),
                "calendar": True,
            }
        )
    return events


def _saved_event(row):
    metadata = row["metadata"]
    detail = metadata.get("presentation") or {}
    description = f"{row['title']} {detail.get('comment') or ''}"
    kind = next(
        (name for name, pattern in TYPE_LABELS if pattern.search(description)),
        "meeting",
    )
    start = metadata.get("meeting_starts_at")
    if start:
        try:
            parsed = datetime.fromisoformat(start)
            local = parsed.astimezone(NEWARK)
            start = (
                local.isoformat()
                if parsed.tzinfo
                and local.date().isoformat() == metadata["meeting_date"]
                else None
            )
        except (TypeError, ValueError):
            start = None
    return {
        "source_id": row["source_id"],
        "version": row["version"],
        "url": row["url"],
        "label": row["title"],
        "kind": kind,
        "meeting_date": metadata["meeting_date"],
        "meeting_starts_at": start,
        "meeting_time": metadata.get("meeting_time"),
        "location": metadata.get("location"),
        "calendar": False,
    }


def _saved_rows(database, first, now):
    today = now.date()
    end = today + timedelta(days=90)

    def in_window(row):
        try:
            value = row["metadata"]["meeting_date"]
            day = date.fromisoformat(value)
            return value == day.isoformat() and today <= day <= end
        except (KeyError, TypeError, ValueError):
            return False

    rows = {}
    if first and in_window(first):
        rows[first["source_id"]] = first
    if Path(database).is_file():
        try:
            for row in civic_briefings.meetings(
                database, keep=in_window, oldest_first=True
            ):
                rows[row["source_id"]] = row
        except (ValueError, sqlite3.Error):
            pass
    return rows.values()


def _same_listing(annual, event):
    if annual["meeting_date"] != event["meeting_date"]:
        return False
    if event["kind"] != "meeting":
        return annual["kind"] == event["kind"]
    return bool(
        event["meeting_starts_at"]
        and event["meeting_starts_at"] == annual["meeting_starts_at"]
    )


def _upcoming(event, now):
    start = event["meeting_starts_at"]
    if start:
        return datetime.fromisoformat(start) > now
    day = now.date().isoformat()
    return event["meeting_date"] > day or (
        event["calendar"] and event["meeting_date"] == day
    )


def _usable(row, source, active_ids):
    if source["status"] != "ok":
        return False
    if row["source_id"] in active_ids:
        return True
    # An independently imported meeting can be newer than the bounded API list.
    try:
        return datetime.fromisoformat(row["fetched_at"]) >= datetime.fromisoformat(
            source["fetched_at"]
        )
    except (KeyError, TypeError, ValueError):
        return False


def next_event(database, live, *, kind=None):
    """Merge date-specific updates and reviewed annual dates in Newark-local order.

    A missing row in Legistar's partial list is not a cancellation. A matching
    saved cancellation, or a fresh same-meeting time change, overrides the annual slot.
    """
    now = datetime.fromisoformat(live["server_now"]).astimezone(NEWARK)
    source = live["sources"]["council"]
    first = live["coverage"]["next_meeting"]
    ids = set(source.get("data", {}).get("upcoming_ids", []))
    if first:
        ids.add(first["source_id"])
    annual = annual_events() if now.date() >= ANNUAL_COVERAGE_FROM else []
    events = []
    for row in _saved_rows(database, first, now):
        event = _saved_event(row)
        canceled = civic_live_council.canceled(row["metadata"])
        matched = [item for item in annual if _same_listing(item, event)]
        usable = _usable(row, source, ids)
        if source["status"] == "stale" and matched:
            # A failed later check cannot reinstate an earlier, superseded annual time.
            event["stale"] = True
            usable = True
        if not usable and not canceled and source["status"] != "unavailable":
            continue
        if matched and event["kind"] == "meeting":
            event["kind"] = matched[0]["kind"]
        annual = [item for item in annual if item not in matched]
        if not canceled:
            events.append(event)
    return min(
        (
            event
            for event in (*events, *annual)
            if (not kind or event["kind"] == kind) and _upcoming(event, now)
        ),
        key=lambda event: (
            event["meeting_date"],
            event["meeting_starts_at"] or "",
            event["calendar"],
        ),
        default=None,
    )
