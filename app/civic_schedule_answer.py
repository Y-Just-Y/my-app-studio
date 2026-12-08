"""Answer upcoming council schedule questions directly from published dates."""

from datetime import date, datetime
import re

from app import civic_live, civic_schedule, civic_store

_RULES_ID = "newark-council-meeting-rules"
_RULES_TEXT = (
    "Rules II–IV give the standard meeting arrangements at City Hall. "
    "Pre-meeting conferences usually start at 10 AM and use the Council Chamber "
    "or conference room. Regular meetings normally start at 12:30 PM on the first "
    "Wednesday and 6:30 PM on the third Wednesday in the Council Chamber. "
    "The Clerk sets the July and August regular meeting times. "
    "Special conferences ordinarily start at 10 AM on the second and fourth "
    "Tuesdays. A specially called meeting or an exception needs its own notice."
)
# Excluding other subjects prevents a question about, for example, the school
# board, a particular ordinance, a vote, or next year's budget from binding here.
_SCHEDULE_WORDS = set(
    "a about after again am and any are at be can coming could council city "
    "date dates day do does find for give going happen held hey hi i in is it its "
    "know let like listed location me meet meeting meetings municipal newark next "
    "now of on one or place please scheduled schedule see session should show soon "
    "start starting starts tell that the there this time to upcoming us want when "
    "where which will with would what whats s d calendar "
    "regular special pre conference premeeting nextup nearest following up "
    "available saved public get happening you your our nj new jersey taking takes "
    "meets look".split()
)


def requested(question, *, meeting_context=False):
    """Identify schedule requests, keeping dated, agenda and other subjects separate."""
    normalized = re.sub(r"[’']", " ", question.lower())
    normalized = re.sub(r"\b(?:meting|meating|meetng)\b", "meeting", normalized)
    normalized = re.sub(r"\b(?:counsil|councel|councial)\b", "council", normalized)
    words = set(re.findall(r"[\w]+", normalized))
    reference = bool(
        words & {"meeting", "meetings", "session", "conference", "premeeting"}
    ) or ("council" in words and bool(words & {"meet", "meets", "next", "upcoming"}))
    if not reference and not (meeting_context and "next" in words):
        return False
    if normalized.rstrip(" ?!.").endswith(" about") or (
        "regular" in words and bool({"special", "conference", "pre"} & words)
    ):
        return False
    if not words <= _SCHEDULE_WORDS:
        return False
    return bool(words & {"next", "upcoming", "nearest", "coming"}) or (
        "when" in words and "council" in words and bool({"meet", "meets"} & words)
    )


def _card(source_id, url, title, text, *, day=None):
    ordinal = day.timetuple().tm_yday if day else 1
    period = day.isoformat() if day else "Rules II–V"
    return {
        "source_id": source_id,
        "chunk_id": f"{source_id}-v1-{ordinal:03d}",
        "version": 1,
        "url": url,
        "title": title,
        "heading": title,
        "text": text,
        "period_label": period,
        "document_status": "Published council schedule",
        "kind": "council_schedule",
        "metadata": {"kind": "council_schedule"},
        "fetched_at": None,
    }


def document_cards(source_id):
    """Expose the same dated extracts in chat and the public versioned source reader."""
    if source_id == _RULES_ID:
        return [
            _card(
                source_id,
                civic_schedule.RULES,
                "Municipal Council Rules",
                _RULES_TEXT,
            )
        ]
    if source_id not in {
        f"newark-council-calendar-{year}" for year in civic_schedule.CALENDARS
    }:
        return []
    by_day = {}
    for entry in civic_schedule.annual_events():
        if entry["source_id"] == source_id:
            by_day.setdefault(entry["meeting_date"], []).append(entry)
    cards = []
    for day, events in sorted(by_day.items()):
        ident = date.fromisoformat(day)
        title = f"{ident.year} Municipal Council meeting calendar"
        labels = ", ".join(event["label"] for event in events)
        cards.append(
            _card(
                source_id,
                events[0]["url"],
                title,
                f"{day} — {labels}.",
                day=ident,
            )
        )
    return cards


def _evidence(database, event):
    if event["calendar"]:
        return [
            row
            for row in document_cards(event["source_id"])
            if row["period_label"] == event["meeting_date"]
        ]
    version = event["version"]
    rows = civic_store.get_chunks(database, [f"{event['source_id']}-v{version}-001"])
    if not rows or rows[0]["metadata"].get("meeting_date") != event["meeting_date"]:
        return []
    row = rows[0]
    return [
        {
            key: row[key]
            for key in (
                "source_id",
                "chunk_id",
                "version",
                "url",
                "title",
                "heading",
                "text",
                "fetched_at",
                "source_updated_at",
            )
        }
        | {
            "metadata": {"kind": "meeting"},
            "kind": "meeting",
            "period_label": event["meeting_date"],
        }
    ]


def _sentence(event):
    day = date.fromisoformat(event["meeting_date"])
    label = (
        event["label"]
        if event["calendar"]
        else {
            "regular": "regular council meeting",
            "conference": "pre-meeting conference",
            "special": "special council meeting",
        }.get(event["kind"], "council meeting")
    )
    text = (
        f"The next {label.lower()} is scheduled for {day:%A, %B} {day.day}, {day.year}"
    )
    if event["meeting_starts_at"]:
        starts = datetime.fromisoformat(event["meeting_starts_at"])
        clock = starts.strftime("%I:%M %p").lstrip("0")
        text += f" at {clock} Eastern"
    else:
        text += " (start time unconfirmed)"
    location = event["location"]
    if location in ("Council Chamber", "Council Chamber, City Hall"):
        text += " in the Council Chamber"
        if "City Hall" in location:
            text += " at City Hall"
    elif location:
        text += " at " + location
    return text + "."


def answer(database, question, *, now=None):
    """Use the same upcoming selection as the homepage without a model request."""
    live = civic_live.snapshot(database, now=now)
    lowered = question.lower()
    kind = next(
        (kind for kind in ("regular", "special", "conference") if kind in lowered), None
    )
    if not kind and re.search(r"\bpre[- ]?meeting\b", lowered):
        kind = "conference"
    event = civic_schedule.next_event(database, live, kind=kind)
    result = {
        "mode": "source_search",
        "model": None,
        "answer_method": "record_fields",
        "retrieval": "council_schedule",
        "provenance": "From saved records · no AI call",
        "sources": [],
        "citation_ids": [],
        "insufficient_evidence": True,
        "answer": (
            "I couldn’t verify the next "
            + (kind + " " if kind else "")
            + "council meeting from the published schedules I have. "
            "Check the Newark City Clerk for a newer meeting notice."
        ),
    }
    if not event:
        result["sources"] = [
            {
                "title": "Newark City Clerk",
                "url": civic_schedule.CLERK,
                "chunk_id": None,
            }
        ]
        return result
    events = [event]
    if kind is None and event["kind"] in {"conference", "special"}:
        regular = civic_schedule.next_event(database, live, kind="regular")
        if regular and regular["meeting_date"] >= event["meeting_date"]:
            events.append(regular)
    parts, citations = [], {}
    for selected in events:
        cards = _evidence(database, selected)
        if not cards:
            if selected is event:
                return result
            continue
        parts.append(_sentence(selected))
        citations.update((card["chunk_id"], card) for card in cards)
    if any(selected["calendar"] for selected in events):
        if any(
            selected["calendar"]
            and (selected["meeting_starts_at"] or selected["location"])
            for selected in events
        ):
            rules = document_cards(_RULES_ID)[0]
            citations[rules["chunk_id"]] = rules
        parts.append(
            "The dates come from the Clerk’s annual schedule. "
            "Check for changes to the usual times and locations."
        )
    else:
        parts.append(
            "The saved calendar is partial. Check the official listing for changes."
        )
    if any(selected.get("stale") for selected in events):
        parts.append(
            "The latest council feed check failed or is overdue. "
            "Reconfirm the saved listing with the City Clerk."
        )
    result.update(
        answer=" ".join(parts),
        citation_ids=list(citations),
        sources=list(citations.values()),
        insufficient_evidence=False,
    )
    if not event["calendar"]:
        result["meeting_context"] = {
            "source_id": event["source_id"],
            "version": event["version"],
            "title": event["label"],
            "profile_url": "/meetings/" + event["source_id"],
        }
    return result
