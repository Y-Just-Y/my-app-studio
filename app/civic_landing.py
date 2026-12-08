"""Build the homepage leads from saved readings and reviewed public records."""

from datetime import datetime
import hashlib
import json
from zoneinfo import ZoneInfo

from app import civic_landing_webcast, civic_live_format, civic_sources, civic_store

NEWARK = ZoneInfo("America/New_York")
CALENDAR = (
    "https://www.newarknj.gov/DocumentCenter/View/2682/"
    "2026-Municipal-Council-Meeting-CalendarPDF"
)
CLERK = "https://www.newarknj.gov/166/Office-of-the-City-Clerk"
# Dates and standard start times from the Clerk's published December 2026 calendar.
PUBLISHED_SCHEDULE = (
    (datetime(2026, 12, 8, 10, tzinfo=NEWARK), "Special council meeting"),
    (datetime(2026, 12, 15, 10, tzinfo=NEWARK), "Pre-meeting conference"),
    (datetime(2026, 12, 16, 18, 30, tzinfo=NEWARK), "Regular council meeting"),
)
SPOTLIGHTS = (
    (
        "newark-agenda-517743-v1-001",
        "Housing · November 16",
        "Council authorized a New Street redevelopment agreement",
        "The approved agreement covers a proposal for 215 affordable and workforce "
        "homes at 271–285 New Street.",
        "Which meetings listed resolution 26-1480?",
        "https://newark.legistar.com/LegislationDetail.aspx?"
        "G=76B7E664-B393-4911-9914-3B4B31917701&ID=8327274"
        "&GUID=8D2EC0D4-8EF2-4555-9E4C-EE8EDE046876",
    ),
    (
        "newark-agenda-517479-v1-002",
        "Housing · November 5",
        "Council granted a 25-year Clinton Heights tax abatement",
        "The adopted ordinance grants the abatement for the project "
        "at 722–728 Clinton Avenue.",
        "Which meetings listed ordinance 26-1056?",
        "https://newark.legistar.com/LegislationDetail.aspx?"
        "G=76B7E664-B393-4911-9914-3B4B31917701&ID=8291488"
        "&GUID=9751F78D-3D6C-4640-9437-CC0BA3094530",
    ),
    (
        "newark-agenda-stage-517769-v1-001",
        "Transportation · November 24",
        "Council listed city towing rules for first reading",
        "The November 24 agenda placed an ordinance about towing and vehicle storage "
        "rules under First Reading.",
        "Which meetings listed ordinance 26-1443?",
        "https://legistar1.granicus.com/Newark/meetings/2026/11/"
        "302235_A_Municipal_Council_26-11-24_Meeting_Agenda.pdf#page=4",
    ),
)


def _local_time(value):
    return f"{value.hour % 12 or 12}:{value.minute:02d} {value:%p %Z}"


def _scheduled_at(value):
    return f"{value:%A, %B} {value.day} · {_local_time(value)}"


def _meeting(database, live, now):
    check = civic_landing_webcast.read(database, now)
    checked_at = _local_time(check["checked_at"].astimezone(NEWARK)) if check else None
    if check and check["title"]:
        return {
            "status": "live",
            "label": check["title"],
            "url": civic_landing_webcast.PUBLISHER,
            "watch_label": "Open Newark’s webcast",
            "calendar_url": CLERK,
            "note": f"Official webcast checked at {checked_at}.",
        }
    note = (
        f"No live council webcast listed at {checked_at}."
        if check
        else "Live webcast status is unverified."
    )
    upcoming = live["coverage"]["next_meeting"]
    if upcoming and live["sources"]["council"]["status"] == "ok":
        metadata = upcoming["metadata"]
        if start := metadata.get("meeting_starts_at"):
            return {
                "status": "scheduled",
                "label": upcoming["title"],
                "time_label": _scheduled_at(
                    datetime.fromisoformat(start).astimezone(NEWARK)
                ),
                "location": metadata.get("location"),
                "url": civic_sources.source_page_url(upcoming),
                "calendar_url": CLERK,
                "note": note,
            }
    for start, name in PUBLISHED_SCHEDULE:
        if start > now:
            return {
                "status": "scheduled",
                "label": name,
                "time_label": _scheduled_at(start),
                "location": "Council Chamber, City Hall",
                "note": (
                    "Annual calendar and standard start time. "
                    "Check for schedule changes. " + note
                ),
                "calendar_url": CALENDAR,
            }
    return {
        "status": "unknown",
        "label": "Check the council schedule",
        "calendar_url": CLERK,
        "note": f"No upcoming meeting is available in the saved schedule. {note}",
    }


def readings(database, live):
    """Use the same clock and source cache as the rest of the dashboard."""
    now = datetime.fromisoformat(live["server_now"]).astimezone(NEWARK)
    weather = live["sources"]["weather"]
    current = weather["data"].get("current", {})
    observed = current.get("as_of")
    if observed:
        observed = datetime.fromisoformat(observed).astimezone(NEWARK)
    temperature = current.get("temperature_f")
    result = {
        "meeting": _meeting(database, live, now),
        "weather": {
            "temperature": (
                f"{civic_live_format.number(temperature)} °F"
                if temperature is not None
                else None
            ),
            "condition": current.get("condition"),
            "observed_label": (
                f"Model reading · {_scheduled_at(observed)}" if observed else None
            ),
            "stale": weather["available"] and weather["status"] != "ok",
            "url": civic_sources.source_page_url("weather"),
        },
    }
    result["revision"] = hashlib.sha256(
        json.dumps(result, sort_keys=True).encode()
    ).hexdigest()
    return result


def spotlights(database):
    """Show editorial picks only when their exact supporting citation is available."""
    chunks = {
        chunk["chunk_id"]: chunk
        for chunk in civic_store.get_chunks(database, [item[0] for item in SPOTLIGHTS])
    }
    return [
        {
            "label": label,
            "title": title,
            "summary": summary,
            "question": question,
            "href": href,
            "source_href": original,
        }
        for chunk_id, label, title, summary, question, original in SPOTLIGHTS
        if chunk_id in chunks
        and (href := civic_sources.source_page_url(chunks[chunk_id]))
    ]
