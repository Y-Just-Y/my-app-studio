"""Read-only date and meeting resolution shared by both Ask Newark modes."""

import calendar
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from app import civic_briefings, civic_live_council

MONTHS = {
    name.lower(): number
    for number in range(1, 13)
    for name in (calendar.month_name[number], calendar.month_abbr[number])
}
MONTH_PATTERN = "|".join(sorted(MONTHS, key=len, reverse=True))
_DATE = re.compile(
    rf"\b({MONTH_PATTERN})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b", re.I
)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_US_DATE = re.compile(r"(?<![\w/])(\d+)/(\d+)(?:/(\d+(?:/\d+)*))?(?![\w/])")
_US_DASH_DATE = re.compile(r"(?<![\w-])(\d{1,2})-(\d{1,2})-(\d+)(?![\w-])")
YEAR_PATTERN = re.compile(r"(?<![\w-])(?:19|20|21)\d{2}\b")
DIRECTION = re.compile(r"\b(?:next|upcoming|last|previous|latest|recent)\b", re.I)
_UNSUPPORTED_PERIOD = re.compile(
    r"\b(?:last|this|next|previous)\s+(?:week|month|year)\b",
    re.I,
)
_WEEKDAY = re.compile(r"\b(?:" + "|".join(calendar.day_name) + r")\b", re.I)


def current_time(value=None):
    """Return an aware local Newark instant for date and schedule comparisons."""
    moment = value or datetime.now(ZoneInfo("America/New_York"))
    if moment.tzinfo is None:
        raise ValueError("Use an aware current time.")
    return moment.astimezone(ZoneInfo("America/New_York"))


def _calendar_fields(match, separate_year):
    if match.re is _ISO_DATE:
        year, month, day = match.groups()
    else:
        month, day, year = match.groups()
        if match.re is _DATE:
            month = MONTHS[month.lower()]
        elif len(month) > 2 or len(day) > 2 or (year and len(year) not in {2, 4}):
            return {"invalid": True}
    # Civic's US shorthand uses the 2000s. A four-digit year is always literal.
    if year and len(year) == 2:
        year = "20" + year
    if year and separate_year and year != separate_year:
        return {"invalid": True}
    year = year or separate_year
    try:
        parsed = date(int(year or 2000), int(month), int(day))
    except ValueError:
        return {"invalid": True}
    return {
        "month": parsed.month,
        "day": parsed.day,
        **({"year": parsed.year} if year else {}),
    }


def _explicit_date(question):
    """Resolve explicit calendar fields only; do not guess an omitted year."""
    dates = [
        match
        for pattern in (_ISO_DATE, _US_DATE, _US_DASH_DATE, _DATE)
        for match in pattern.finditer(question)
    ]
    years = set(YEAR_PATTERN.findall(question))
    if len(years) > 1 or len(dates) > 1:
        return {"invalid": True}
    year = next(iter(years), None)
    if dates:
        return _calendar_fields(dates[0], year)
    fields = {"year": int(year)} if year else {}
    month = re.search(rf"\b({MONTH_PATTERN})\b", question, re.I)
    if month and not (
        month[0].lower() == "may" and re.match(r"may\s+i\b", question, re.I)
    ):
        fields["month"] = MONTHS[month[1].lower()]
    return fields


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
        constraint = {"year": day.year, "month": day.month, "day": day.day}
    weekdays = {day.casefold() for day in _WEEKDAY.findall(question)}
    if weekdays and (
        constraint.keys() != {"year", "month", "day"}
        or weekdays != {date(**constraint).strftime("%A").casefold()}
    ):
        return {"invalid": True}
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
        if civic_live_council.canceled(row["metadata"]):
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
        clarification = (
            "Open the meeting listings in the Briefing desk to choose a session."
            if constraint.keys() == {"year", "month", "day"}
            else "Please include the full date and year."
        )
        return None, "More than one saved meeting matches. " + clarification
    if dated:
        return dated[0][0], None
    requested = ""
    if constraint.keys() == {"year", "month", "day"}:
        day = date(**constraint)
        requested = f" for {calendar.month_name[day.month]} {day.day}, {day.year}"
    return None, (
        f"I don’t have a matching verified schedule{requested} in this selected "
        "collection. Missing records in this partial calendar do not mean "
        "no meeting exists."
    )
