"""Read-only date and meeting resolution shared by both Ask Newark modes."""

import calendar
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from app import civic_briefings

MONTHS = {
    name.lower(): number
    for number in range(1, 13)
    for name in (calendar.month_name[number], calendar.month_abbr[number])
}
MONTH_PATTERN = "|".join(sorted(MONTHS, key=len, reverse=True))
_DATE = re.compile(
    rf"\b({MONTH_PATTERN})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b", re.I
)
YEAR_PATTERN = re.compile(r"(?<![\w-])(?:19|20|21)\d{2}\b")
DIRECTION = re.compile(r"\b(?:next|upcoming|last|previous|latest|recent)\b", re.I)
_UNSUPPORTED_PERIOD = re.compile(
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"(?:last|this|next|previous)\s+(?:week|month|year))\b",
    re.I,
)


def current_time(value=None):
    """Return an aware local Newark instant for date and schedule comparisons."""
    moment = value or datetime.now(ZoneInfo("America/New_York"))
    if moment.tzinfo is None:
        raise ValueError("Use an aware current time.")
    return moment.astimezone(ZoneInfo("America/New_York"))


def _explicit_date(question):
    """Resolve explicit calendar fields only; do not guess an omitted year."""
    if len(set(YEAR_PATTERN.findall(question))) > 1 or (
        len(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", question))
        + len(_DATE.findall(question))
        > 1
    ):
        return {"invalid": True}
    iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", question)
    if iso:
        try:
            day = date.fromisoformat(iso[1])
        except ValueError:
            return {"invalid": True}
        return {"year": day.year, "month": day.month, "day": day.day}
    match = _DATE.search(question)
    if not match:
        month = re.search(rf"\b({MONTH_PATTERN})\b", question, re.I)
        years = YEAR_PATTERN.findall(question)
        if (
            month
            and month[0].lower() == "may"
            and re.match(r"may\s+i\b", question, re.I)
        ):
            month = None
        return {
            **({"year": int(years[0])} if years else {}),
            **({"month": MONTHS[month[1].lower()]} if month else {}),
        }
    month, day = MONTHS[match[1].lower()], int(match[2])
    year = int(match[3]) if match[3] else None
    try:
        date(year or 2000, month, day)
    except ValueError:
        return {"invalid": True}
    return {"month": month, "day": day, **({"year": year} if year else {})}


def date_constraint(question, moment=None):
    """Resolve explicit and relative calendar dates or flag a conflict."""
    constraint = _explicit_date(question)
    relative = [
        offset
        for label, offset in (("today", 0), ("tomorrow", 1), ("yesterday", -1))
        if re.search(rf"\b{label}\b", question, re.I)
    ]
    if constraint.get("invalid") or len(relative) > 1:
        return {"invalid": True}
    if relative:
        day = current_time(moment).date() + timedelta(days=relative[0])
        if not matches(day, constraint):
            return {"invalid": True}
        return {"year": day.year, "month": day.month, "day": day.day}
    return constraint


def record_date(row):
    """Read a valid date from the saved public meeting metadata."""
    try:
        return date.fromisoformat(row["metadata"]["meeting_date"])
    except (KeyError, TypeError, ValueError):
        return None


def matches(day, constraint):
    """Check every supplied field against a known date."""
    return not constraint.get("invalid") and all(
        getattr(day, field) == value for field, value in constraint.items()
    )


def _starts(row):
    try:
        moment = datetime.fromisoformat(row["metadata"]["meeting_starts_at"])
    except (KeyError, TypeError, ValueError):
        return None
    return moment.astimezone(ZoneInfo("America/New_York")) if moment.tzinfo else None


def has_selector(question):
    """Report an explicit date/direction, including a period needing clarification."""
    return bool(
        DIRECTION.search(question)
        or _UNSUPPORTED_PERIOD.search(question)
        or date_constraint(question)
    )


def select(database, question, moment=None, *, default_past=False):
    """Resolve a public listing conservatively from one date or direction."""
    moment = current_time(moment)
    if _UNSUPPORTED_PERIOD.search(question):
        return None, "Please give a calendar date or ask for the latest saved meeting."
    constraint = date_constraint(question, moment)
    if constraint.get("invalid"):
        return None, "Please choose one valid saved meeting date."
    directions = {
        match[0].lower() in {"next", "upcoming"}
        for match in DIRECTION.finditer(question)
    }
    if len(directions) > 1:
        return None, "Please ask about one past or upcoming meeting at a time."
    future = next(iter(directions), None)
    if (
        future is None
        and not constraint
        and (
            default_past
            or re.search(
                r"\b(?:happened|summary|summarize|summarise|overview|discussed|was)\b",
                question,
                re.I,
            )
        )
    ):
        future = False

    def keep(row):
        day, starts = record_date(row), _starts(row)
        if not day or not matches(day, constraint):
            return False
        if future is None:
            return True
        if str(row["metadata"].get("status", "")).lower() in {"canceled", "cancelled"}:
            return False
        if starts:
            return (starts.timestamp() > moment.timestamp()) == future
        return day > moment.date() if future else day < moment.date()

    dated = [
        (row, record_date(row))
        for row in civic_briefings.meetings(
            database, keep=keep, oldest_first=future is True
        )
    ]
    if future is not None:
        dated.sort(
            key=lambda pair: (
                pair[1],
                (
                    _starts(pair[0]).timestamp()
                    if _starts(pair[0])
                    else datetime.combine(
                        pair[1], datetime.min.time(), tzinfo=moment.tzinfo
                    ).timestamp()
                ),
            ),
            reverse=not future,
        )
    else:
        dated.sort(key=lambda pair: pair[1], reverse=True)
    if constraint and len(dated) > 1:
        return None, (
            "More than one saved meeting matches. Please include a complete date "
            "and year; this answer cannot choose between those listings."
        )
    return (
        (dated[0][0], None)
        if dated
        else (
            None,
            (
                "I don’t have a matching verified schedule in this selected "
                "collection. Missing records in this partial calendar do not "
                "mean no meeting exists."
            ),
        )
    )
