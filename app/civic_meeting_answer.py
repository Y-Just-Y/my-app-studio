"""Pure, bounded composition from one caller-supplied public meeting snapshot."""

from datetime import date
import re

from app import civic_graph, civic_store

MAX_TEXT = 2000
LIMIT = "The saved listing does not confirm what happened or whether any item passed."
_OUTCOME = re.compile(
    r"\b(?:decisions?|decided|actions?|attendance|attendees|roll\s*call|votes?|"
    r"voted|approved|passed|adopted|rejected)\b"
    r"|\bwho\s+(?:attended|was\s+present)\b"
    r"|\b(?:did|was|were|has|have)\b.{0,100}\b(?:pass|approve|adopt|reject|"
    r"decide|occur|happen|held|meet|take\s+place)\b",
    re.I,
)
_OVERVIEW = re.compile(
    r"\b(?:summari[sz]e|summary|overview|recap|rundown|brief(?:ly|ing)?|"
    r"gist|highlights|"
    r"details|key\s+(?:points|takeaways)|short\s+version|"
    r"what(?:'s|\s+is|\s+was)\s+on\s+the\s+agenda)\b",
    re.I,
)
_BRIEF_OVERVIEW = re.compile(
    r"\b(?:key\s+(?:details|points|takeaways)|brief(?:ly|ing)?|gist|highlights|"
    r"(?:quick|short|concise)\s+(?:meeting\s+)?"
    r"(?:summary|recap|overview|rundown|version)|"
    r"(?:just|only)\s+(?:the\s+)?details)\b",
    re.I,
)
_AGENDA_TOPICS = re.compile(
    r"\b(?:about(?=\s*[?.!]*$)|discuss(?:ed)?|covered|talk\s+about|"
    r"on\s+the\s+agenda|agenda\s+topics)\b",
    re.I,
)
_SPEAKER_QUESTION = re.compile(
    r"\bwho\b[^?!.]{0,80}\b(?:spoke|speak|spoken|speaking|talked|said|testified|"
    r"addressed|"
    r"(?:gave|made)\s+(?:public\s+)?(?:remarks?|comments?))\b"
    r"|\b(?:who|which|what|list|show|name|identify)\b[^?!.]{0,80}\bspeakers?\b",
    re.I,
)
_SPEAKER_TERMS = set(
    "speak spoke spoken speaking said speaker name names identify during people "
    "addressed testified".split()
)
_GENERIC = set(
    "a an the and or to of for from in on at by with about it its this that these "
    "those i we you your me my our they them can could would should do does did "
    "is are was were be been have has had how what when where which who why "
    "please tell show give get find know information data city newark civic "
    "municipal council "
    "meeting meetings agenda agendas event events most recent latest last previous "
    "next upcoming one ones happened happen discussed discuss talk talked came up "
    "covered "
    "overview summary summarize summarise main point points highlight highlights "
    "topic topics list cover covers "
    "more details detail some context content contents recap brief briefly key "
    "quick short version briefing gist rundown takeaways takeaway few sentences share "
    "just only simply kindly concise concisely full complete detailed whole entire "
    "week weeks month months year years monday tuesday wednesday thursday friday "
    "saturday sunday today tomorrow yesterday "
    "important explain explanation saved record records item items matter listed "
    "reported "
    "status stage stages file number type s january february march april may june "
    "july august september october november december jan feb mar apr jun jul aug "
    "sep oct "
    "nov dec".split()
)
_URL = re.compile(r"\b(?:[a-z][a-z0-9+.-]{1,15}://|javascript:|data:|www\.)\S+", re.I)
_PURPOSE = re.compile(
    r"\bBY\s+(?:ESTABLISHING|ADOPTING|AMENDING|CREATING|AUTHORIZING|DESIGNATING)\b"
    r"|\b(?:ADOPTING|ESTABLISHING|AUTHORIZING|CREATING|DESIGNATING)\b",
    re.I,
)
_SECTION_SUBJECT = re.compile(
    r"\bADDING\s+SECTION\s+[\w.:-]+,\s+([^,;.]{5,120})(?=[,;.]|$)", re.I
)
_NEXT_CLAUSE = re.compile(r";|,\s+(?:(?:AND\s+)?BY|PURSUANT\s+TO)\s+", re.I)
_STAGE_QUESTION = re.compile(r"\b(?:stage|status|reading)\b", re.I)
_BOILERPLATE = re.compile(
    r"^(?:(?:Newark\s+)?Municipal\s+Council\s+agenda\s+item\b|"
    r"(?:Agenda file|Record type|Reported.*status|Matter status(?: reported[^:.]*)?|"
    r"Meeting date|"
    r"Scheduled time|Location|Agenda publication status|Agenda stage(?: on [\d-]+)?|"
    r"Agenda number)\s*[:.])",
    re.I,
)


def _clean(value, maximum=160):
    if not isinstance(value, str):
        return ""
    return " ".join(_URL.sub("[link omitted]", value).split())[:maximum]


def _words(value):
    return {
        word[:-1] if word.endswith("s") and len(word) > 4 else word
        for word in re.findall(r"[\w]+(?:-[\w]+)*", value.lower())
        if word not in _GENERIC
        and not word.isdecimal()
        and not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}|\d{1,2}-\d{1,2}-(?:\d{2}|\d{4})|\d{1,2}(?:st|nd|rd|th)",
            word,
        )
    }


def overview_question(question):
    """Recognize a request for a brief without relying on a particular phrase."""
    return bool(_OVERVIEW.search(question)) and (
        not _words(question) or speaker_list_question(question)
    )


def speaker_question(question):
    """Distinguish asking who spoke from attendance and agenda-topic requests."""
    return bool(_SPEAKER_QUESTION.search(question))


def speaker_list_question(question):
    """A meeting-wide list cannot identify who spoke on a particular topic."""
    return speaker_question(question) and _words(question) <= _SPEAKER_TERMS


def _window(text, keywords, maximum, *, purpose=False):
    if len(text) <= maximum:
        return text
    anchors = []
    if purpose and (match := _PURPOSE.search(text)):
        anchors.append(match.start())
    anchors.extend(
        max(0, match.start() - maximum // 3)
        for match in re.finditer(r"[\w]+(?:-[\w]+)*", text)
        if keywords & _words(match[0])
    )
    windows = []
    for anchor in anchors or [0]:
        start = anchor
        if start and not text[start - 1].isspace():
            start = text.find(" ", start) + 1 or start
        end = min(len(text), start + maximum - 2)
        if end < len(text) and not text[end].isspace():
            end = max(start, text.rfind(" ", start, end))
        excerpt = text[start:end].strip()
        windows.append(
            (
                len(keywords & _words(excerpt)),
                ("…" if start else "") + excerpt + ("…" if end < len(text) else ""),
            )
        )
    return max(windows, key=lambda row: row[0])[1]


def _title(card):
    match = re.search(r"(?im)^\s*Title:\s*(.+)", card["text"][:6000])
    title = _clean(match[1] if match else card.get("title"), 6000)
    if file_number := _clean(card["metadata"].get("matter_file"), 32):
        title = re.sub(rf"^(?:{re.escape(file_number)}\s*[·:—-]\s*)+", "", title)
    return title or "Selected saved item"


def _matching(cards, source_id, version, kind, event_id=None):
    if (
        not isinstance(source_id, str)
        or not 1 <= len(source_id) <= 100
        or isinstance(version, bool)
        or not isinstance(version, int)
        or version < 1
    ):
        return []
    pattern = re.compile(rf"{re.escape(source_id)}-v{version}-\d{{3}}")
    result = []
    for card in cards[:78]:
        if not isinstance(card, dict):
            continue
        metadata = card.get("metadata", {})
        if not isinstance(metadata, dict) or not isinstance(card.get("chunk_id"), str):
            continue
        event_matches = event_id is None or (
            metadata.get("event_id") == event_id
            and not isinstance(metadata.get("event_id"), bool)
        )
        if all(
            (
                card.get("source_id") == source_id,
                card.get("version") == version,
                not isinstance(card.get("version"), bool),
                pattern.fullmatch(card["chunk_id"]),
                metadata.get("kind") == kind,
                _clean(card.get("text"), 6000),
                event_matches,
            )
        ):
            result.append(card)
    return result[:3]


def _header(card, profile, *, defaulted=False, agenda_topics=False):
    metadata = card["metadata"]
    if agenda_topics and not defaulted:
        return _agenda_lead(card)
    facts = [
        _clean(metadata.get(key), size)
        for key, size in (
            ("meeting_date", 32),
            ("meeting_time", 40),
            ("timezone", 40),
            ("location", 90),
        )
    ]
    text = (
        ("Latest past saved council listing" if defaulted else "Saved meeting listing")
        + (": " + " · ".join(filter(None, facts)) if any(facts) else "")
        + "."
    )
    if agenda := _clean(
        metadata.get("agenda_status") or profile.get("agenda_status"), 70
    ):
        text += " Agenda publication label: " + agenda + "."
    if minutes := _clean(
        metadata.get("minutes_status") or profile.get("minutes_status"), 70
    ):
        text += " Reported minutes label: " + minutes + "."
    return text


def _agenda_lead(meeting):
    """Introduce agenda topics using the date of the cited meeting record."""
    try:
        day = date.fromisoformat(meeting["metadata"].get("meeting_date", ""))
    except (TypeError, ValueError):
        return "The saved agenda includes these items."
    return f"The saved agenda for {day:%B} {day.day}, {day.year} includes these items."


def _excerpt(card, keywords, title):
    candidates = []
    for index, sentence in enumerate(
        re.split(r"(?<=[.!?])\s+|\n+", card["text"][:6000])
    ):
        text = _clean(re.sub(r"^\s*Title:\s*", "", sentence, flags=re.I), 6000)
        if (
            len(text) < 20
            or text.casefold().rstrip(". ") in title.casefold()
            or _BOILERPLATE.search(text)
            or re.search(
                r"does not establish|consult the linked|imported public meeting|"
                r"agenda listing is not evidence|limited import does not include",
                text,
                re.I,
            )
        ):
            continue
        overlap = len(keywords & _words(text))
        if not keywords or overlap:
            candidates.append((overlap, -index, text))
    return (
        _window(max(candidates)[2], keywords, 240, purpose=True) if candidates else ""
    )


def _ranked_items(profile, cards, meeting, keywords):
    event_id = meeting["metadata"].get("event_id")
    if isinstance(event_id, bool) or not isinstance(event_id, int) or event_id <= 0:
        return []
    result, seen = [], set()
    items = profile.get("items", [])
    for position, item in enumerate(items[:25] if isinstance(items, list) else []):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("source_id"), str)
            or item["source_id"] in seen
        ):
            continue
        matches = _matching(
            cards, item.get("source_id"), item.get("version"), "agenda_item", event_id
        )
        if not matches:
            continue
        seen.add(item["source_id"])
        card = max(
            matches,
            key=lambda row: (
                _score(row, keywords),
                bool(_excerpt(row, keywords, _title(row))),
            ),
        )
        score = _score(card, keywords)
        if not keywords or score:
            result.append((score, -position, card))
    return [row[2] for row in sorted(result, key=lambda row: (-row[0], -row[1]))[:3]]


def _score(card, keywords):
    metadata = card["metadata"]
    files = {word for word in keywords if civic_graph.FILE_PATTERN.fullmatch(word)}
    if files and metadata.get("matter_file") not in files:
        return 0
    types = keywords & {"ordinance", "resolution"}
    if types:
        kind = _clean(metadata.get("matter_type"), 45) or _title(card)
        if not types & _words(kind):
            return 0
        # Shared record types cannot qualify an unrelated item for a topical answer.
        keywords = keywords - types or types
    text_words = _words(
        " ".join(
            part
            for part in re.split(r"(?<=[.!?])\s+|\n+", card["text"][:6000])
            if not _BOILERPLATE.search(part.strip())
        )
    )
    fields = " ".join(
        _clean(metadata.get(key), 100)
        for key in ("matter_file", "matter_type", "agenda_stage", "agenda_number")
    )
    return 2 * len(keywords & text_words) + len(
        keywords & _words(_clean(card.get("title"), 500) + " " + fields)
    )


def _title_lead(identity, raw_title, keywords):
    """Favor a named section or purpose clause over a long statutory preamble."""
    subject = _SECTION_SUBJECT.search(raw_title)
    if subject and (not keywords or keywords & _words(subject[1])):
        label, fragment = " concerns ", subject[1]
    else:
        label, clause = " · ", raw_title
        if purpose := _PURPOSE.search(raw_title):
            candidate = _NEXT_CLAUSE.split(raw_title[purpose.start() :], maxsplit=1)[0]
            candidate = re.sub(r"^by\s+", "", candidate, flags=re.I)
            if not keywords or keywords & _words(candidate):
                label, clause = " on ", candidate
        if label == " on " and not keywords:
            # A closing parenthesis often encloses a long list of parcel addresses.
            # Keep the complete purpose in the short reply and full title in details.
            clause = re.sub(
                r"\s+\(\d[\d\s,&-]+(?:ROUTES?|STREETS?|AVENUES?)\b[^()]*\)\s*[.]?$",
                "",
                clause,
                flags=re.I,
            )
        maximum = 185 if label == " on " and not keywords else 145
        fragment = _window(clause, keywords, maximum, purpose=label == " · ")
    return identity + label + (fragment.lower() if fragment.isupper() else fragment)


def _item_lines(card, keywords):
    """Keep the useful part of the cited title or excerpt in the first view."""
    metadata = card["metadata"]
    raw_title = _title(card)
    file_number = _clean(metadata.get("matter_file"), 32)
    record_type = _clean(metadata.get("matter_type"), 45)
    identity = " ".join(filter(None, (record_type or "Item", file_number)))
    excerpt = _excerpt(card, keywords, raw_title)
    detail_excerpt = excerpt or _excerpt(card, set(), raw_title)
    lead = _title_lead(identity, raw_title, keywords)
    if keywords and detail_excerpt:
        if len(detail_excerpt) <= 145 and keywords & _words(raw_title):
            lead = f"{lead.rstrip('.')}. “{detail_excerpt.rstrip('.')}”"
        elif excerpt:
            preview = _window(excerpt, keywords, 145)
            lead = f'{identity} · “{preview.rstrip(".")}”'

    # Keep a source's wording and any longer context available without adding facts.
    detail_title = _window(raw_title, keywords, 300, purpose=True)
    detail = f"{identity} · {detail_title}"
    if detail_excerpt:
        detail += f"\n“{detail_excerpt}”"
    end = "" if lead.endswith((".", "…", "?", "!")) else "."
    return f"• {lead}{end}", detail


def _stage(card, cards, meeting_date):
    metadata = card["metadata"]
    if not meeting_date or metadata.get("meeting_date") != meeting_date:
        return "", None
    identifier = civic_store.agenda_stage_source_id(card["source_id"])
    if identifier:
        for candidate in cards[:153]:
            if (
                not isinstance(candidate, dict)
                or candidate.get("source_id") != identifier
            ):
                continue
            matches = _matching(
                [candidate], identifier, candidate.get("version"), "agenda_stage"
            )
            if matches and civic_store.agenda_stage_matches(card, candidate):
                stage = _clean(candidate["metadata"].get("agenda_stage"), 100)
                if stage:
                    return stage, candidate["chunk_id"]
    return _clean(metadata.get("agenda_stage"), 100), None


def _dated_item(card, cards, meeting_date, keywords, *, show_unavailable):
    lead, detail = _item_lines(card, keywords)
    stage, stage_id = _stage(card, cards, meeting_date)
    citations = [card["chunk_id"]]
    if stage:
        lead += f" Agenda stage: {stage.rstrip('.')}."
    elif show_unavailable:
        lead += " The agenda stage for this meeting is unavailable in the saved record."
    if stage_id:
        citations.append(stage_id)
    return lead, citations, detail


def _availability(profile, question):
    media = profile.get("media") or {}
    media = media if isinstance(media, dict) else {}
    documents = media.get("documents", [])
    labels = (
        {
            row.get("label")
            for row in documents[:5]
            if isinstance(row, dict) and row.get("url")
        }
        if isinstance(documents, list)
        else set()
    )
    parts = []
    for token, label, supplied in (
        ("agenda", "agenda document", "Official agenda file" in labels),
        ("minutes", "minutes document", "Official minutes file" in labels),
        ("video|recording", "recording", bool(media.get("video"))),
    ):
        if re.search(rf"\b(?:{token}|documents?|links?)\b", question, re.I):
            parts.append(label + (" link saved" if supplied else " link not supplied"))
    if re.search(r"\bminutes\b", question, re.I):
        if status := _clean(profile.get("minutes_status"), 70):
            parts.append("reported minutes label: " + status)
    return (
        "Saved profile: "
        + "; ".join(parts)
        + ". Missing links do not establish absence."
    )


def _finish(parts, method, *, truncated=False, media=False):
    lines, used, details = [], [], []
    footer = LIMIT
    if media:
        footer += " No minutes or recording contents were analyzed."
    if truncated:
        footer += " The supplied context was shortened."
    remaining = MAX_TEXT - len(footer) - 2
    for text, identifiers, detail in parts:
        if text and len(text) + 1 <= remaining:
            lines.append(text)
            used.extend(identifiers)
            if detail:
                details.append(detail)
            remaining -= len(text) + 1
    answer = {
        "text": "\n".join([*lines, footer]),
        "used": list(dict.fromkeys(used)),
        "missing": False,
        "method": method,
    }
    if details:
        answer["details"] = "\n\n".join(details)
    return answer


def _missing(text):
    return {
        "text": text[:MAX_TEXT],
        "used": [],
        "missing": True,
        "method": "insufficient_evidence",
    }


def compose_speakers(profile, meeting, question, *, defaulted=False, evidence=None):
    """Use verified meeting-wide speaker labels or explain their absence."""
    day = _clean(meeting["metadata"].get("meeting_date"), 32)
    label = f"the {day} meeting" if day else "this meeting"
    lead = (
        f"The latest past saved council listing is {day}. " if defaulted and day else ""
    )
    if evidence and speaker_list_question(question):
        names = [_clean(name, 100) for name in evidence["speakers"][:12]]
        used = [row["chunk_id"] for row in evidence["source_passages"]]
        if names and all(names) and used:
            text = lead + f"The saved evidence names these speakers for {label}: "
            text += ", ".join(names) + "."
            if evidence["partial"] or len(evidence["speakers"]) > len(names):
                text += " The saved speaker coverage is partial."
            return {
                "text": text,
                "used": used,
                "missing": False,
                "method": "speaker_records",
            }
    media = profile.get("media") or {}
    text = (
        lead
        + f"I don’t have verified speaker information for that question about {label}."
    )
    if isinstance(media, dict) and media.get("video"):
        text += " The meeting profile links to the official recording."
    return _missing(text)


def _claim_answer(profile, meeting, question, *, defaulted, speaker_evidence):
    if _OUTCOME.search(question):
        return _missing(
            "These saved records do not verify decisions, who voted, attendance "
            "or final passage at this meeting. A reported status or media link "
            "alone cannot establish those outcomes."
        )
    return compose_speakers(
        profile, meeting, question, defaulted=defaulted, evidence=speaker_evidence
    )


def compose(context, question, *, defaulted=False, speaker_evidence=None):
    """Compose public saved context; this function performs no retrieval or actions."""
    context = context if isinstance(context, dict) else {}
    profile, cards = context.get("profile"), context.get("cards")
    if (
        not isinstance(question, str)
        or not isinstance(profile, dict)
        or not isinstance(cards, list)
    ):
        return _missing("No usable saved meeting context was supplied.")
    matches = _matching(
        cards, profile.get("source_id"), profile.get("source_version"), "meeting"
    )
    if not matches:
        return _missing(
            "The current meeting passage is unavailable; "
            "a profile summary alone is not evidence."
        )
    question = question[:1000]
    speaker = speaker_question(question)
    if _OUTCOME.search(question) or (speaker and not overview_question(question)):
        return _claim_answer(
            profile,
            matches[0],
            question,
            defaulted=defaulted,
            speaker_evidence=speaker_evidence,
        )
    meeting, keywords = matches[0], set() if speaker else _words(question)
    stage_requested = bool(_STAGE_QUESTION.search(question))
    if re.search(
        r"\b(?:video|recording|minutes|documents?|links?)\b", question, re.I
    ) or (not stage_requested and re.search(r"\bagenda\s+file\b", question, re.I)):
        return _finish(
            [(_availability(profile, question), [meeting["chunk_id"]], "")],
            "meeting_context",
            truncated=bool(context.get("truncated")),
            media=True,
        )
    items = _ranked_items(profile, cards, meeting, keywords)
    if not keywords and _BRIEF_OVERVIEW.search(question):
        items = items[:1]
    if keywords and not items:
        return _missing(
            "No current selected linked passage supports that topic for this "
            "meeting. The collection is partial; this does not establish that "
            "the topic was absent."
        )
    parts = []
    if not keywords:
        parts.append(
            (
                _header(
                    meeting,
                    profile,
                    defaulted=defaulted,
                    agenda_topics=items and _AGENDA_TOPICS.search(question),
                ),
                [meeting["chunk_id"]],
                "",
            )
        )
    if speaker:
        verified = compose_speakers(
            profile, meeting, question, evidence=speaker_evidence
        )
        parts.append((verified["text"], verified["used"], ""))
    parts.extend(
        _dated_item(
            card,
            cards,
            meeting["metadata"].get("meeting_date"),
            keywords,
            show_unavailable=stage_requested,
        )
        for card in items
    )
    if not items:
        excerpt = _excerpt(meeting, set(), _clean(meeting.get("title")))
        parts.append(
            (
                "This listing has no saved agenda items. "
                "The official agenda may list more.",
                [meeting["chunk_id"]],
                f"“{excerpt}”" if excerpt else "",
            )
        )
    return _finish(
        parts,
        "extractive" if keywords else "meeting_context",
        truncated=bool(context.get("truncated")),
    )
