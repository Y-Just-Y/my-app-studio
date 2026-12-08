"""A read-only graph of linked Newark agenda evidence in the current SQLite corpus."""

from datetime import date
from itertools import combinations, islice
import re
import sqlite3

from app import civic_store

FILE_PATTERN = re.compile(r"(?<![\w-])[0-9]{2}-[0-9]{3,5}(?![\w-])")
MEETING_ID = re.compile(r"newark-meeting-([1-9][0-9]{0,12})")
MAX_OCCURRENCES = 3
MAX_RELATIONSHIPS = 10
_MAX_MATCHES = 12
_DATE_PARTS = {"year": (1, 4), "month": (6, 2), "day": (9, 2)}
# Discard contradictory source identities before either bounded graph query.
_ITEM_ID_WHERE = """AND (json_extract(metadata, '$.event_item_id') IS NULL OR (
    json_type(metadata, '$.event_item_id') = 'integer'
    AND json_extract(metadata, '$.event_item_id') BETWEEN 1 AND 9999999999999
    AND source_id = 'newark-agenda-' || json_extract(metadata, '$.event_item_id')
))"""


def file_numbers(question):
    """Recognize exact Newark file numbers without treating a date as a file."""
    return tuple(dict.fromkeys(FILE_PATTERN.findall(question[:1000])))


def _first_chunks(connection, identifiers):
    result = {}
    for row in civic_store.context_chunks(connection, identifiers):
        if civic_store.official_source_url(row["url"]):
            result.setdefault(row["source_id"], row)
    return result


def _kind(row):
    return row["metadata"].get("kind")


def _positive_id(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 10**13


def _event(row):
    identifier = row["metadata"].get("event_id")
    return identifier if _positive_id(identifier) else None


def _day(row):
    value = row["metadata"].get("meeting_date")
    try:
        return value if date.fromisoformat(value).isoformat() == value else None
    except (TypeError, ValueError):
        return None


def _file(row):
    number = row["metadata"].get("matter_file")
    return (
        number if isinstance(number, str) and FILE_PATTERN.fullmatch(number) else None
    )


def _item_id_matches(row):
    item_id = row["metadata"].get("event_item_id")
    return item_id is None or (
        _positive_id(item_id) and row["source_id"] == f"newark-agenda-{item_id}"
    )


def _agenda_item(row):
    return (
        _kind(row) == "agenda_item"
        and civic_store.agenda_stage_source_id(row["source_id"]) is not None
        and _item_id_matches(row)
        and _event(row) is not None
        and _day(row) is not None
        and _file(row) is not None
    )


def _meeting_event(meeting):
    if (
        meeting
        and _kind(meeting) == "meeting"
        and (event_id := _event(meeting)) is not None
        and meeting["source_id"] == f"newark-meeting-{event_id}"
    ):
        return event_id
    return None


def _listed_at(item, meeting, *, allow_undated_topic=False):
    event_id = _event(item)
    if (
        event_id is None
        or _meeting_event(meeting) != event_id
        or not _item_id_matches(item)
    ):
        return False
    if allow_undated_topic and item["metadata"].get("meeting_date") is None:
        return True
    day = _day(item)
    return day is not None and _day(meeting) == day


def meeting_agenda(connection, meeting):
    """Walk a meeting to its saved agenda topics in the caller's read snapshot."""
    event_id = _meeting_event(meeting)
    if event_id is None:
        return []
    # Older imports recorded the Legistar event ID alone. It identifies a topic
    # on the agenda, while a dated stage still requires its own matching evidence.
    rows = connection.execute(
        f"""SELECT source_id, title, url, version, metadata FROM civic_sources
           WHERE json_extract(metadata, '$.kind') = 'agenda_item'
             AND json_type(metadata, '$.event_id') = 'integer'
             AND json_extract(metadata, '$.event_id') = ?
             AND (json_extract(metadata, '$.meeting_date') = ?
                  OR json_extract(metadata, '$.meeting_date') IS NULL)
             {_ITEM_ID_WHERE}
           ORDER BY json_extract(metadata, '$.meeting_date') IS NULL, source_id
           LIMIT 25""",
        (event_id, _day(meeting)),
    )
    items = (civic_store.source_row(row) for row in rows)
    return [
        item
        for item in items
        if civic_store.official_source_url(item["url"])
        and _listed_at(item, meeting, allow_undated_topic=True)
    ]


def _stage_details(row):
    metadata = row["metadata"]
    stage = metadata.get("agenda_stage")
    number = metadata.get("agenda_number")
    if (
        not isinstance(stage, str)
        or not 1 <= len(stage) <= 100
        or not civic_store.official_source_url(metadata.get("agenda_stage_source_url"))
    ):
        return None, None
    return stage, number if isinstance(number, str) and len(number) <= 30 else None


def _matching_items(connection, number, event_id, date_fields):
    values = [number, event_id, event_id]
    date_conditions = []
    for field, (start, length) in _DATE_PARTS.items():
        if field in date_fields:
            date_conditions.append(
                f"AND CAST(substr(json_extract(metadata, '$.meeting_date'), "
                f"{start}, {length}) AS INTEGER) = ?"
            )
            values.append(date_fields[field])
    date_where = " ".join(date_conditions)
    identifiers = [
        row["source_id"]
        for row in connection.execute(
            f"""
            SELECT source_id FROM civic_sources
            WHERE json_extract(metadata, '$.kind') = 'agenda_item'
              AND json_extract(metadata, '$.matter_file') = ?
              AND (? IS NULL OR json_extract(metadata, '$.event_id') = ?)
              {date_where}
              {_ITEM_ID_WHERE}
            ORDER BY json_extract(metadata, '$.meeting_date') DESC, source_id
            LIMIT ?
            """,
            (*values, _MAX_MATCHES + 1),
        )
    ]
    rows = _first_chunks(connection, identifiers)
    return [row for row in rows.values() if _agenda_item(row)], len(
        identifiers
    ) > _MAX_MATCHES


def _linked_records(connection, items):
    return _first_chunks(
        connection,
        (
            identifier
            for item in items
            for identifier in (
                f"newark-meeting-{_event(item)}",
                civic_store.agenda_stage_source_id(item["source_id"]),
            )
        ),
    )


def _occurrence(item, rows):
    meeting = rows[f"newark-meeting-{_event(item)}"]
    stage = rows.get(civic_store.agenda_stage_source_id(item["source_id"]))
    if stage and not civic_store.agenda_stage_matches(item, stage):
        stage = None
    reading, number = _stage_details(stage or item)
    # The item documents the file and the meeting documents the date.
    evidence = [item, meeting]
    if stage and reading:
        evidence.append(stage)
    return {
        "meeting_date": _day(meeting),
        "meeting_source_id": meeting["source_id"],
        "item_source_id": item["source_id"],
        "agenda_stage": reading,
        "agenda_number": number,
        "citation_ids": [row["chunk_id"] for row in evidence],
    }, evidence


def _ordinance_context(connection, number, event_id, *, date_fields=None, stages=()):
    items, capped = _matching_items(connection, number, event_id, date_fields or {})
    rows = _linked_records(connection, items)
    items = [
        item
        for item in items
        if _listed_at(item, rows.get(f"newark-meeting-{_event(item)}"))
    ]
    result = {
        "file_number": number,
        "occurrences": [],
        "source_passages": [],
        "truncated": capped,
        "ambiguous": len(
            {
                value
                for item in items
                if _positive_id(value := item["metadata"].get("matter_id"))
            }
        )
        > 1,
    }
    if result["ambiguous"]:
        return result
    cited = {}
    for item in items:
        occurrence, evidence = _occurrence(item, rows)
        if any(
            stage.casefold() not in (occurrence["agenda_stage"] or "").casefold()
            for stage in stages
        ):
            continue
        if len(result["occurrences"]) == MAX_OCCURRENCES:
            result["truncated"] = True
            break
        result["occurrences"].append(occurrence)
        for row in evidence:
            cited.setdefault(row["chunk_id"], row)
    result["source_passages"] = list(cited.values())
    return result if result["occurrences"] else None


def ordinance_context(
    database, file_number, *, meeting_source_id=None, date_fields=None, stages=()
):
    """Walk file to occurrence to meeting and dated stage in one read snapshot."""
    if not isinstance(file_number, str) or not FILE_PATTERN.fullmatch(file_number):
        return None
    meeting = None
    if meeting_source_id is not None:
        meeting = (
            MEETING_ID.fullmatch(meeting_source_id)
            if isinstance(meeting_source_id, str)
            else None
        )
        if meeting is None:
            return None
    try:
        with civic_store.read_snapshot(database) as connection:
            if connection is not None:
                return _ordinance_context(
                    connection,
                    file_number,
                    int(meeting[1]) if meeting else None,
                    date_fields=date_fields,
                    stages=stages,
                )
    except (sqlite3.Error, OSError):
        return None
    return None


def _neighbors(connection, seeds):
    stage_rows = [
        row
        for row in seeds
        if _kind(row) == "agenda_stage"
        and civic_store.agenda_stage_source_id(
            row["metadata"].get("agenda_item_source_id")
        )
        == row["source_id"]
    ]
    parents = _first_chunks(
        connection, [row["metadata"]["agenda_item_source_id"] for row in stage_rows]
    )
    items = [row for row in seeds if _agenda_item(row)]
    for stage in stage_rows:
        item = parents.get(stage["metadata"]["agenda_item_source_id"])
        if (
            item
            and _agenda_item(item)
            and civic_store.agenda_stage_matches(item, stage)
        ):
            yield item
            items.append(item)
    rows = _linked_records(connection, items)
    for item in items:
        stage = rows.get(civic_store.agenda_stage_source_id(item["source_id"]))
        if stage and civic_store.agenda_stage_matches(item, stage):
            yield stage
        meeting = rows.get(f"newark-meeting-{_event(item)}")
        if _listed_at(item, meeting):
            yield meeting


def expand(database, rows, *, max_extra=3, question=""):
    """Add a few current connected passages to existing keyword/vector seeds."""
    seeds = list(islice(rows, 10))
    seen = {row["source_id"] for row in seeds}
    requested = file_numbers(question)
    maximum = min(3, max_extra)
    if maximum <= 0 or (not seeds and len(requested) != 1):
        return []
    additional = {}
    try:
        with civic_store.read_snapshot(database) as connection:
            if connection is None:
                return []
            if len(requested) == 1:
                context = _ordinance_context(connection, requested[0], None)
                if context:
                    # Prioritize evidence for distinct occurrences within the cap.
                    passages = context["source_passages"]
                    for kind in ("agenda_item", "agenda_stage", "meeting"):
                        for row in passages:
                            if _kind(row) == kind:
                                additional.setdefault(row["source_id"], row)
            for row in _neighbors(connection, seeds):
                additional.setdefault(row["source_id"], row)
    except (sqlite3.Error, OSError):
        return []
    return [row for identifier, row in additional.items() if identifier not in seen][
        :maximum
    ]


def _edge(source, relation, target):
    return {
        "from_source_id": source["source_id"],
        "relation": relation,
        "to_source_id": target["source_id"],
        "evidence_chunk_ids": [source["chunk_id"], target["chunk_id"]],
    }


def _same_matter(first, second):
    first_id = first["metadata"].get("matter_id")
    second_id = second["metadata"].get("matter_id")
    return (
        _positive_id(first_id)
        and _positive_id(second_id)
        and first_id == second_id
        and _file(first) == _file(second)
        and _event(first) != _event(second)
    )


def relationships(rows):
    """Emit only typed edges whose two supporting citations are in the context."""
    by_id = {}
    for row in islice(rows, 10):
        if civic_store.official_source_url(row["url"]):
            by_id.setdefault(row["source_id"], row)
    items = [row for row in by_id.values() if _agenda_item(row)]
    edges = []
    for item in items:
        meeting = by_id.get(f"newark-meeting-{_event(item)}")
        if _listed_at(item, meeting):
            edges.append(_edge(item, "listed_at", meeting))
        stage = by_id.get(civic_store.agenda_stage_source_id(item["source_id"]))
        if stage and civic_store.agenda_stage_matches(item, stage):
            edges.append(_edge(item, "stage_documented_by", stage))
    edges.extend(
        _edge(first, "same_matter", second)
        for first, second in combinations(items, 2)
        if _same_matter(first, second)
    )
    return edges[:MAX_RELATIONSHIPS]
