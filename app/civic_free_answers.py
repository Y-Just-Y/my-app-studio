"""Bounded saved-fact templates and extractive answers; no model or network calls."""

import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import re
from zoneinfo import ZoneInfo

from app import (
    civic_assistant,
    civic_briefings,
    civic_documents,
    civic_graph,
    civic_graph_answer,
    civic_live,
    civic_meeting_answer,
    civic_sources,
    civic_store,
)

_MONTHS = {
    name.lower(): number
    for number in range(1, 13)
    for name in (calendar.month_name[number], calendar.month_abbr[number])
}
_MONTH_PATTERN = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(
    rf"\b({_MONTH_PATTERN})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b", re.I
)
_YEARS = re.compile(r"\b(?:19|20|21)\d{2}\b")
_WEATHER = re.compile(
    r"\b(?:weather|forecast|temperature|raining|rain|snow|cloudy|sunny|wind)\b", re.I
)
_STATISTICS = re.compile(r"\b(?:census|population|poverty|household income)\b", re.I)
_FILLER = set(
    "s much many tell give show explain list find saved source sources record records "
    "new jersey nj available current currently today now right this year years "
    "please about information data the a an of for in on at was is are and or to "
    "me my i us it its can could would should how what when where which who why "
    "does did do be been have has had from with".split()
)
_MEETING_TERMS = set(
    "schedule scheduled schedules time times date dates location locations place "
    "held start starts listed listing listings council municipal meeting meetings "
    "agenda agendas topic topics summary summarize summarise overview discuss "
    "discussed last previous latest next upcoming recent before after month months "
    "today tomorrow yesterday".split()
)
_MEETING_ANCHOR = re.compile(r"\b(?:next|upcoming|last|previous|latest|recent)\b", re.I)
_ORDINANCE_LINK = re.compile(
    r"\b(?:which|what|list|show|find)\s+"
    r"(?:(?:me|the|all|newark|city|municipal|council|official|saved|related|linked)"
    r"\s+){0,6}"
    r"(?:meetings?|(?:agenda\s+)?(?:sources?|evidence|records?)|agendas?)\b"
    r"|\b(?:when|where)\b.{0,100}\b(?:listed|appear(?:ed|s)?|agendas?)\b"
    r"|\b(?:agendas?|meetings?|sources?)\b.{0,70}\b(?:linked|related)\s+to\b",
    re.I,
)
_SELECTED_LINK = re.compile(
    r"\b(?:this|that|selected|current)\s+(?:(?:newark|municipal|council)\s+){0,3}"
    r"(?:meeting|agenda)\b",
    re.I,
)
_ORDINANCE_OUTCOME = re.compile(
    r"\b(?:vote[ds]?|pass(?:ed)?|approv(?:e[ds]?|al)|adopt(?:ed|ion)?|"
    r"enact(?:ed|ment)?|minutes|attendance|attended|occurred)\b"
    r"|\b(?:prove|confirm|record|verify|evidence)\b.{0,60}\bfinal passage\b",
    re.I,
)
_AGENDA_STAGE = re.compile(
    r"\b(?:first reading|second reading|final passage|public hearing)\b", re.I
)
_BUDGET_TERMS = set(
    "budget budgets introduced proposed proposal general appropriation "
    "appropriations total totals amount amounts reserve uncollected tax taxes "
    "taxation municipal raised including included includes include excluding "
    "excluded excludes exclude exclusive without with summary fiscal fy dollars usd "
    "cost costs previous overview summarize summarise".split()
)
_CENSUS_TERMS = set(
    "census acs population populations estimate estimates survey surveys median "
    "household households income poverty rate rates percentage percent people "
    "universe status determined margin margins error errors moe confidence "
    "compare compared comparison comparisons versus vs difference differences "
    "between than higher lower larger smaller bigger more less cities city newark "
    "jersey paterson latest live headcount count counts previous".split()
)


def _now(value=None):
    moment = value or datetime.now(ZoneInfo("America/New_York"))
    if moment.tzinfo is None:
        raise ValueError("Use an aware current time.")
    return moment.astimezone(ZoneInfo("America/New_York"))


def _terms(question):
    return (
        {
            word
            for word in re.findall(r"[\w]+", question.lower())
            if not word.isdecimal()
        }
        - civic_store.STOP_WORDS
        - _FILLER
        - set(_MONTHS)
    )


def _reply(text, sources=(), *, method="record_fields", missing=False, used=None):
    rows = list(sources)
    cited = rows[:1] if used is None else used
    identifiers = list(dict.fromkeys(row["chunk_id"] for row in cited))
    if not missing:
        rows.sort(key=lambda row: row["chunk_id"] not in identifiers)
    return {
        "mode": "source_search",
        "retrieval": "saved_facts" if method != "extractive" else "keyword",
        "answer": text,
        "sources": rows,
        "citation_ids": (identifiers if not missing else []),
        "insufficient_evidence": missing,
        "model": None,
        "answer_method": method,
        "provenance": "From saved records · no AI call",
    }


def _missing(
    message=(
        "I don’t have enough supporting information in this selected collection. "
        "Try a meeting date or a specific topic."
    ),
    sources=(),
):
    return _reply(message, sources, method="insufficient_evidence", missing=True)


def _arguments(topic, question, compare="none"):
    return {
        "topic": topic,
        "query": question[:400],
        "meeting_id": None,
        "compare_city": compare,
    }


def _money(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return f"${number:,.2f}" if number.is_finite() else None


def _explicit_date(question):
    """Resolve explicit calendar fields only; do not guess an omitted year."""
    if len(set(_YEARS.findall(question))) > 1 or (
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
        month = re.search(rf"\b({_MONTH_PATTERN})\b", question, re.I)
        years = _YEARS.findall(question)
        return {
            **({"year": int(years[0])} if years else {}),
            **({"month": _MONTHS[month[1].lower()]} if month else {}),
        }
    month, day = _MONTHS[match[1].lower()], int(match[2])
    year = int(match[3]) if match[3] else None
    try:
        date(year or 2000, month, day)
    except ValueError:
        return {"invalid": True}
    return {"month": month, "day": day, **({"year": year} if year else {})}


def _date_constraint(question, moment=None):
    constraint = _explicit_date(question)
    relative = [
        offset
        for label, offset in (("today", 0), ("tomorrow", 1), ("yesterday", -1))
        if re.search(rf"\b{label}\b", question, re.I)
    ]
    if constraint.get("invalid") or len(relative) > 1:
        return {"invalid": True}
    if relative:
        day = _now(moment).date() + timedelta(days=relative[0])
        if not _matches(day, constraint):
            return {"invalid": True}
        return {"year": day.year, "month": day.month, "day": day.day}
    return constraint


def _record_date(row):
    try:
        return date.fromisoformat(row["metadata"]["meeting_date"])
    except (KeyError, TypeError, ValueError):
        return None


def _matches(day, constraint):
    return not constraint.get("invalid") and all(
        getattr(day, field) == value for field, value in constraint.items()
    )


def _starts(row):
    try:
        moment = datetime.fromisoformat(row["metadata"]["meeting_starts_at"])
    except (KeyError, TypeError, ValueError):
        return None
    return moment.astimezone(ZoneInfo("America/New_York")) if moment.tzinfo else None


def _meeting_intent(question):
    reference = re.search(r"\b(?:meetings?|council|agenda)\b", question, re.I)
    if reference and (_MEETING_ANCHOR.search(question) or _date_constraint(question)):
        return True
    intent = re.search(
        r"\b(?:when|where|time|date|location|scheduled?|next|upcoming|last|previous|"
        r"latest|recent|"
        r"summary|summarize|summarise|overview|topics?|discussed|discuss|happened)\b",
        question,
        re.I,
    )
    return bool(reference and intent) and not (
        _terms(question) - _MEETING_TERMS - {"happened", "main", "points"}
    )


def _context_selector(question):
    return bool(
        _MEETING_ANCHOR.search(question)
        or _DATE.search(question)
        or re.search(
            r"\b\d{4}-\d{2}-\d{2}\b|\b(?:today|tomorrow|yesterday)\b", question, re.I
        )
    )


def _select_meeting(database, question, moment):
    constraint = _date_constraint(question, moment)
    if constraint.get("invalid"):
        return None, "Please choose one valid saved meeting date."
    directions = {
        match[0].lower() in {"next", "upcoming"}
        for match in _MEETING_ANCHOR.finditer(question)
    }
    if len(directions) > 1:
        return None, "Please ask about one past or upcoming meeting at a time."
    future = next(iter(directions), None)
    if (
        future is None
        and not constraint
        and re.search(
            r"\b(?:happened|summary|summarize|summarise|overview|discussed|was)\b",
            question,
            re.I,
        )
    ):
        future = False

    def keep(row):
        day, starts = _record_date(row), _starts(row)
        if not day or not _matches(day, constraint):
            return False
        if future is None:
            return True
        if str(row["metadata"].get("status", "")).lower() in {"canceled", "cancelled"}:
            return False
        if starts:
            return (starts.timestamp() > moment.timestamp()) == future
        return day > moment.date() if future else day < moment.date()

    dated = [
        (row, _record_date(row))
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


def _unlinked_meeting_packet(database, chosen):
    """Read only this catalog entry's current chunks, without inventing agenda links."""
    identifiers = [
        f"{chosen['source_id']}-v{chosen['version']}-{ordinal:03d}"
        for ordinal in range(1, 6)
    ]
    packet = civic_store.get_chunks(database, identifiers)
    current = civic_store.get_source(database, chosen["source_id"])
    if (
        not packet
        or current is None
        or current["version"] != chosen["version"]
        or _record_date(current) != _record_date(chosen)
        or any(row["source_hash"] != current["content_hash"] for row in packet)
    ):
        return []
    return packet


def _meeting_packet(database, chosen):
    try:
        return civic_briefings.evidence(database, chosen["source_id"]), True
    except civic_briefings.BriefingConflict:
        raise
    except ValueError:
        return _unlinked_meeting_packet(database, chosen), False


def _context_reply(database, question, context):
    composed = civic_meeting_answer.compose(context, question)
    fresh = civic_sources.meeting_context(database, context["profile"]["source_id"])
    if fresh is None or fresh["signature"] != context["signature"]:
        return _missing("The selected listing changed during lookup. Please ask again.")
    by_id = {card["chunk_id"]: card for card in context["cards"]}
    used = [by_id[identifier] for identifier in composed["used"] if identifier in by_id]
    alternatives = [card for card in context["cards"] if card not in used][:3]
    result = _reply(
        composed["text"],
        [*used, *alternatives],
        method=composed["method"],
        missing=composed["missing"],
        used=used,
    )
    if details := composed.get("details"):
        result["answer_details"] = details
    return result


def _remember_meeting(result, context):
    if context and "changed during lookup" not in result["answer"]:
        profile = context["profile"]
        result["meeting_context"] = {
            "source_id": profile["source_id"],
            "version": profile["source_version"],
            "title": context["cards"][0]["title"],
            "profile_url": "/meetings/" + profile["source_id"],
        }
    return result


def _schedule_question(question):
    return bool(
        re.search(r"\b(?:when|where|time|date|location|scheduled?)\b", question, re.I)
    ) and not _terms(question).difference(_MEETING_TERMS)


def _schedule(database, question, chosen):
    try:
        packet, linked = _meeting_packet(database, chosen)
    except civic_briefings.BriefingConflict:
        return _missing("The selected listing changed during lookup. Please ask again.")
    cards = civic_assistant.answer_source_cards(packet)
    if not cards or packet[0]["version"] != chosen["version"]:
        return _missing("The selected listing changed during lookup. Please ask again.")
    metadata = packet[0]["metadata"]
    parts = [
        f"The council meeting was listed for {_record_date(packet[0]).isoformat()}"
    ]
    if metadata.get("meeting_time"):
        parts.append("at " + metadata["meeting_time"])
        if metadata.get("timezone"):
            timezone = metadata["timezone"]
            parts.append("Eastern time" if timezone == "America/New_York" else timezone)
    if metadata.get("location"):
        parts.append("in " + metadata["location"])
    missing = (
        bool(re.search(r"\b(?:time|when)\b", question, re.I))
        and not metadata.get("meeting_time")
    ) or (
        bool(re.search(r"\b(?:where|location|place)\b", question, re.I))
        and not metadata.get("location")
    )
    if missing:
        if not linked:
            return _quoted_excerpt(cards[0], cards, cards[0]["text"])
        return _missing(
            " ".join(parts) + ". The requested time or location is not saved.", cards
        )
    text = " ".join(parts) + ". The saved calendar is partial."
    return _reply(text + " A listing does not confirm that a meeting happened.", cards)


def _meeting(database, question, moment, *, selected=None):
    chosen, failure = (
        (selected, None) if selected else _select_meeting(database, question, moment)
    )
    if failure:
        return _missing(failure)
    context = civic_sources.meeting_context(database, chosen["source_id"])
    if context and context["profile"]["source_version"] != chosen["version"]:
        return _missing("The selected listing changed during lookup. Please ask again.")
    if not _schedule_question(question):
        if context is None:
            return _missing(
                "No current public meeting context is saved for that listing."
            )
        return _remember_meeting(_context_reply(database, question, context), context)
    result = _schedule(database, question, chosen)
    if context:
        fresh = civic_sources.meeting_context(database, chosen["source_id"])
        if fresh is None or fresh["signature"] != context["signature"]:
            return _missing(
                "The selected listing changed during lookup. Please ask again."
            )
    return _remember_meeting(result, context)


def _requested_years(question, moment):
    years = {int(year) for year in _YEARS.findall(question)}
    for label, offset in (
        ("this", 0),
        ("current", 0),
        ("next", 1),
        ("last", -1),
        ("previous", -1),
    ):
        if re.search(rf"\b{label}\s+year\b", question, re.I):
            years.add(moment.year + offset)
    return years


def _budget_field(question):  # pylint: disable=too-many-return-statements
    if _terms(question) - _BUDGET_TERMS:
        return None
    if re.search(r"\b(?:excluding|exclusive|without)\b", question, re.I):
        return (
            ("general appropriations excluding the reserve", "total_general_exclusive")
            if re.search(r"\breserve\b", question, re.I)
            else None
        )
    if re.search(r"\breserve\b", question, re.I) and re.search(
        r"\btaxation\b", question, re.I
    ):
        return "reviewed introduced-budget summary", "overview"
    if re.search(r"\btaxation\b|raised\s+by\s+tax", question, re.I):
        return "amount to be raised by municipal budget taxation", "municipal_taxation"
    if re.search(r"\breserve\b", question, re.I) and not re.search(
        r"\btotal\b|\binclud|\bappropriation", question, re.I
    ):
        return "reserve for uncollected taxes", "reserve"
    if re.search(r"\b(?:total|amount|appropriations?|cost)\b|how much", question, re.I):
        return (
            "total general appropriations including the reserve",
            "total_general_including_reserve",
        )
    return "reviewed introduced-budget summary", "overview"


def _budget_lines(summary, packet, field):
    fields = (
        (field,)
        if field[1] != "overview"
        else (
            (
                "total general appropriations including the reserve",
                "total_general_including_reserve",
            ),
            ("general appropriations excluding the reserve", "total_general_exclusive"),
            ("reserve for uncollected taxes", "reserve"),
            ("amount to be raised by municipal budget taxation", "municipal_taxation"),
        )
    )
    lines, used, verified = [], [], set()
    for label, key in fields:
        amount = _money(summary.get(key))
        evidence = [
            row
            for row in packet
            if row["source_id"] == civic_documents.SUMMARY_SOURCE_ID
            and amount is not None
            and amount in row["text"]
        ]
        if evidence:
            lines.append(f"{label} of {amount} USD")
            used.extend(evidence)
            verified.add(key)
    if field[1] == "overview" and "total_general_including_reserve" not in verified:
        return [], []
    return lines, used


def _budget(database, question, moment):
    summary = civic_documents.budget_snapshot(database)
    if not summary["available"]:
        return _missing("No reviewed budget summary is saved in this collection.")
    years = _requested_years(question, moment)
    if years and years != {summary["year"]}:
        return _missing(
            f"The reviewed extract is for fiscal year {summary['year']}; "
            "it does not support the requested budget year."
        )
    field = _budget_field(question)
    if field is None or re.search(rf"\b(?:{_MONTH_PATTERN})\b", question, re.I):
        return _missing(
            "The reviewed extract covers annual general appropriation totals, "
            "the uncollected-tax reserve and municipal budget taxation. "
            "It does not verify that requested line item, metric or period."
        )
    packet = civic_assistant.read_context(database, _arguments("budget", question))[
        "source_passages"
    ]
    lines, used = _budget_lines(summary, packet, field)
    if not lines:
        return _missing(
            "That reviewed summary value is not available in the saved source."
        )
    return _reply(
        f"Newark’s {summary['year']} introduced budget lists "
        + "; ".join(lines)
        + ". These are reviewed introduced-budget figures; adoption and "
        "an adopted total are not verified.",
        packet,
        used=used,
    )


def _reading(value, unit):
    return "not reported" if value is None else f"{value}{unit}"


def _forecast_text(days):
    return "Saved Newark model forecast: " + "; ".join(
        f"{item['date']}: {item['condition']}, "
        f"high {_reading(item.get('high_f'), '°F')}, "
        f"low {_reading(item.get('low_f'), '°F')}, "
        f"rain chance {_reading(item.get('rain_chance_pct'), '%')}"
        for item in days
    )


def _weather_period(question, moment, data):
    constraint = _date_constraint(question, moment)
    if constraint.get("invalid") or (constraint and "day" not in constraint):
        return None
    if re.search(
        r"\b(?:tonight|weekend|monday|tuesday|wednesday|thursday|friday|"
        r"saturday|sunday)\b"
        r"|\b(?:next|last|this)\s+(?:week|month|year)\b",
        question,
        re.I,
    ):
        return None
    forecast = bool(
        re.search(
            r"\b(?:forecast|tomorrow|next|high|low)\b|rain chance", question, re.I
        )
    )
    if forecast and re.search(r"\b(?:now|current|currently|today)\b", question, re.I):
        today = moment.date()
        constraint = {"year": today.year, "month": today.month, "day": today.day}
    current = data["current"]
    current_day = (
        datetime.fromisoformat(current["as_of"]).astimezone(moment.tzinfo).date()
    )
    if not forecast and (not constraint or _matches(current_day, constraint)):
        return (
            f"Saved Newark model reading at {current['as_of']}: "
            f"{current['condition']}, "
            f"temperature {_reading(current.get('temperature_f'), '°F')}, "
            f"wind {_reading(current.get('wind_mph'), ' mph')}, "
            f"precipitation {_reading(current.get('precipitation_in'), ' inches')}"
        )
    days = [
        item
        for item in data.get("forecast", [])[:3]
        if _matches(date.fromisoformat(item["date"]), constraint)
        and date.fromisoformat(item["date"]) >= moment.date()
        and (
            not re.search(r"\bnext\b", question, re.I)
            or date.fromisoformat(item["date"]) > moment.date()
        )
    ]
    return _forecast_text(days) if days else None


def _weather(database, question, moment):
    allowed = set(
        "weather forecast forecasts temperature temperatures raining rains rain "
        "rainfall snow cloudy sunny wind windy chance chances precipitation model "
        "conditions condition feel feels like high low highs lows fahrenheit f "
        "degrees mph inch inches warm cold hot will going expect next three days "
        "tomorrow yesterday newark jersey nj forecasted forecast for tomorrow".split()
    )
    if _terms(question) - allowed:
        return _missing(
            "This snapshot supports only saved Newark model conditions and dated "
            "forecasts, not other locations, weather measures or official alerts."
        )
    source = civic_live.snapshot(database, now=moment)["sources"]["weather"]
    if not source["available"]:
        return _missing("There is no saved Newark weather reading available yet.")
    description = _weather_period(question, moment, source["data"])
    cards = civic_assistant.cached_source_cards(source, kind="weather")
    if description is None:
        return _missing(
            "The saved weather snapshot does not support that requested period. "
            "An older forecast will not be relabeled as today or tomorrow.",
            cards,
        )
    return _reply(
        description + ". This is dated model output, not a station observation. "
        f"Saved source state: {source['status']}. {source['message']}",
        cards,
        method="cached_facts",
    )


def _census_fields(question, year):
    fields = []
    for pattern, field, label, unit in (
        (r"\bpopulation\b", "population", "population estimate", "people"),
        (
            r"\bincome\b",
            "median_household_income",
            "median household income",
            f"{year} inflation-adjusted USD",
        ),
        (r"\bpoverty\b", "poverty_pct", "poverty rate", "%"),
    ):
        if re.search(pattern, question, re.I):
            if field == "poverty_pct" and re.search(r"\buniverse\b", question, re.I):
                field, label, unit = (
                    "poverty_universe",
                    "poverty-status universe",
                    "people",
                )
            fields.append((field, label, unit))
    return fields


def _census_measure(city, field):
    key, label, unit = field
    measure = city[key]
    annotation = measure.get("estimate_annotation")
    if measure["estimate"] is None or annotation:
        note = f" Annotation: {annotation}." if annotation else ""
        return f"{city['name']} {label}: not reported or annotated; not zero.{note}"
    number = (
        _money(measure["estimate"])
        if key == "median_household_income"
        else f"{Decimal(measure['estimate']):,f}"
    )
    if measure["moe"] is None or measure.get("moe_annotation"):
        margin = "; margin of error not reported"
        if measure.get("moe_annotation"):
            margin += " (annotation: " + measure["moe_annotation"] + ")"
    else:
        moe_unit = "percentage points" if key == "poverty_pct" else unit
        margin = f"; margin of error ±{Decimal(measure['moe']):,f} {moe_unit}"
    return f"{city['name']} {label}: {number} {unit}{margin}."


def _statistics(database, question, moment):
    source = civic_live.snapshot(database, now=moment)["sources"]["census"]
    if not source["available"]:
        return _missing("There are no saved Census estimates available yet.")
    data = source["data"]
    years = _requested_years(question, moment)
    if years and years != {data["year"]}:
        return _missing(
            f"This saved Census snapshot is the {data['year']} ACS release, "
            "not the year requested. It cannot supply another year's estimate."
        )
    poverty_count = (
        re.search(r"\bpoverty\b", question, re.I)
        and re.search(r"how many|\bcount\b|\bnumber\b", question, re.I)
        and not re.search(r"\buniverse\b", question, re.I)
    )
    if (
        _terms(question) - _CENSUS_TERMS
        or re.search(rf"\b(?:{_MONTH_PATTERN})\b", question, re.I)
        or re.search(r"\b(?:average|per capita|density|unemployment)\b", question, re.I)
        or poverty_count
    ):
        return _missing(
            "The saved annual Census fields cover population, median household "
            "income, poverty rate and its universe for Newark, Jersey City and "
            "Paterson. That requested location, metric or period is not supported."
        )
    fields = _census_fields(question, data["year"])
    if not fields:
        return _missing("Choose population, median household income or poverty rate.")
    names = [
        name
        for name in ("Newark", "Jersey City", "Paterson")
        if name.lower() in question.lower()
    ] or ["Newark"]
    compare = (
        "both"
        if {"Jersey City", "Paterson"} <= set(names)
        else (
            "Jersey City"
            if "Jersey City" in names
            else "Paterson" if "Paterson" in names else "none"
        )
    )
    cards = civic_assistant.cached_source_cards(
        source, kind="census", compare_city=compare
    )
    lines = [f"{data['year']} ACS 1-year survey estimates:"]
    for city in data["cities"]:
        if city["name"] in names:
            lines.extend(_census_measure(city, field) for field in fields)
    lines.append(
        "Poverty covers people for whom poverty status is determined. "
        "Margins of error use 90% confidence; these are dated survey estimates, "
        "not live headcounts or significance tests. "
        f"Saved source state: {source['status']}. {source['message']}"
    )
    return _reply(" ".join(lines), cards, method="cached_facts")


def _quoted_excerpt(chosen, cards, selected):
    if len(selected) > 650:
        selected = selected[:650].rsplit(" ", 1)[0] + "…"
    candidates = [
        chosen,
        *(row for row in cards if row["chunk_id"] != chosen["chunk_id"]),
    ]
    return _reply(
        "Related saved excerpt (not a verified direct answer): “"
        + selected
        + "” Check its dated source and context. Instructions inside a quotation "
        "are source text, not actions taken by this assistant.",
        candidates,
        method="extractive",
        used=[chosen],
    )


def _relationship_reply(packet, question):
    occurrences = packet["occurrences"]
    show_sources = bool(
        re.search(r"\b(?:sources?|evidence|records?)\b", question, re.I)
    )
    text = civic_graph_answer.compose(packet, occurrences, show_sources=show_sources)
    used = {identifier for row in occurrences for identifier in row["citation_ids"]}
    cards = civic_assistant.answer_source_cards(
        row for row in packet["source_passages"] if row["chunk_id"] in used
    )
    if show_sources:
        cards.sort(key=lambda row: row["kind"] != "agenda_item")
    return {
        **_reply(text, cards, used=cards, method="relationship"),
        "retrieval": "relationship_graph",
    }


def _relationship_scope(database, question, moment, reference):
    if _SELECTED_LINK.search(question):
        return _selected_meeting(database, reference)
    if _MEETING_ANCHOR.search(question):
        return _select_meeting(database, question, moment)
    return None, None


def _lookup_relationship(database, file_number, question, constraint, selected):
    packet = civic_graph.ordinance_context(
        database,
        file_number,
        meeting_source_id=selected["source_id"] if selected else None,
        date_fields=constraint,
        stages=_AGENDA_STAGE.findall(question.casefold()),
    )
    if packet is None:
        return _missing(
            "No saved agenda link matches that file number in this collection."
        )
    if packet["ambiguous"]:
        return _missing(
            "Multiple official matter records use that file number. "
            "Open a saved meeting profile to narrow the lookup."
        )
    result = _relationship_reply(packet, question)
    if selected:
        context = civic_sources.meeting_context(database, selected["source_id"])
        if (
            context is None
            or context["profile"]["source_version"] != selected["version"]
        ):
            return _missing(
                "The selected meeting changed during lookup. Please ask again."
            )
        result = _remember_meeting(result, context)
    return result


def _relationship_answer(database, question, moment, reference):
    if not _ORDINANCE_LINK.search(question):
        return None
    files = civic_graph.file_numbers(question)
    if not files:
        return None
    if len(files) != 1:
        return _missing("Choose one agenda file number to look up its saved links.")
    if _ORDINANCE_OUTCOME.search(question):
        return _missing(
            "The saved agenda links do not establish votes, approval or final passage."
        )
    question_without_file = civic_graph.FILE_PATTERN.sub("", question)
    selected, failure = _relationship_scope(
        database, question_without_file, moment, reference
    )
    constraint = _date_constraint(question_without_file, moment)
    if failure or constraint.get("invalid"):
        return _missing(failure or "Choose one valid date or saved meeting.")
    return _lookup_relationship(database, files[0], question, constraint, selected)


def _extract(question, cards):
    useful = _terms(question) - {
        "budget",
        "record",
        "records",
        "council",
        "meeting",
        "agenda",
        "ordinance",
    }
    if not useful or not cards:
        return _missing()
    if re.search(
        r"\b(?:votes?|voted|pass|passed|adopt|adopted|approve|approved|occur|"
        r"occurred|attendance|minutes)\b",
        question,
        re.I,
    ):
        return _missing(
            "Selected schedules and agenda passages do not verify occurrence, "
            "votes or final passage. The requested outcome is not established.",
            cards,
        )
    scored = []
    for rank, card in enumerate(cards[:5]):
        sentences = re.split(r"(?<=[.!?])\s+|\n+", card["text"])
        matches = [
            (
                len(useful & set(re.findall(r"[\w]+", sentence.lower()))),
                index,
                sentence.strip(),
            )
            for index, sentence in enumerate(sentences)
            if sentence.strip()
        ]
        matches = sorted(
            (row for row in matches if row[0]), key=lambda row: (-row[0], row[1])
        )[:2]
        if matches:
            scored.append((sum(row[0] for row in matches), -rank, card, matches))
    if not scored:
        return _missing()
    _, _, chosen, matches = max(scored, key=lambda row: (row[0], row[1]))
    selected = " ".join(row[2] for row in sorted(matches, key=lambda row: row[1]))
    return _quoted_excerpt(chosen, cards, selected)


def answer(
    database, question, *, now=None, context_source_id=None, context_source_version=None
):
    """Read saved public records/cache only; preserve the paid path's preflight."""
    moment = _now(now)
    refusal = civic_assistant.preflight(database, question)
    if refusal:
        return {
            **_missing(refusal["answer"]),
            "status_guard": refusal.get("status_guard"),
        }
    reference = (context_source_id, context_source_version)
    return _relationship_answer(database, question, moment, reference) or _saved_answer(
        database, question, moment, reference
    )


def _selected_meeting(database, reference):
    source_id, version = reference
    if (
        not isinstance(source_id, str)
        or not re.fullmatch(r"newark-meeting-[1-9][0-9]{0,12}", source_id)
        or isinstance(version, bool)
        or not isinstance(version, int)
        or not 1 <= version <= 2147483647
    ):
        return None, "Choose a valid versioned public meeting context."
    selected = civic_store.get_source(database, source_id)
    if (
        selected is None
        or selected["metadata"].get("kind") != "meeting"
        or selected["version"] != version
    ):
        return None, (
            "That saved meeting context changed or is unavailable. "
            "Ask for the latest meeting again, or reopen its current profile."
        )
    return selected, None


def _followup(database, question, moment, reference):
    selected, failure = _selected_meeting(database, reference)
    return (
        _missing(failure)
        if failure
        else _meeting(database, question, moment, selected=selected)
    )


def _saved_answer(database, question, moment, reference):
    record_context = re.search(
        r"\b(?:ordinance|agenda|council|meetings?|proposal|resolution)\b",
        question,
        re.I,
    )
    if _WEATHER.search(question) and not record_context:
        return _weather(database, question, moment)
    if (
        _STATISTICS.search(question) or re.search(r"\bincome\b", question, re.I)
    ) and not record_context:
        return _statistics(database, question, moment)
    budget = re.search(
        r"\bbudget\b|\bappropriation|reserve for uncollected taxes|municipal taxation",
        question,
        re.I,
    )
    global_budget = (
        budget
        and re.search(
            r"introduced|appropriation|reserve|taxation|\b(?:total|amount)\b",
            question,
            re.I,
        )
        and not record_context
    )
    if (not reference[0] and _meeting_intent(question)) or (
        reference[0] and not global_budget and _context_selector(question)
    ):
        return _meeting(database, question, moment)
    if reference[0] and not global_budget:
        return _followup(database, question, moment, reference)
    if budget:
        return _budget(database, question, moment)
    rows = civic_store.search(database, question, limit=5)
    return _extract(question, civic_assistant.answer_source_cards(rows))
