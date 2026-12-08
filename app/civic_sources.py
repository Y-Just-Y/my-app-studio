"""Free, bounded readers of saved public evidence; never fetch or generate."""

import hashlib
import json
import re
import sqlite3
from urllib.parse import urlencode, urlsplit

from app import civic_assistant, civic_live, civic_live_format, civic_meeting_media
from app import civic_schedule_answer, civic_store
from app.civic_store import source_row

SOURCE_ID = re.compile(r"[A-Za-z0-9._-]{1,100}")
CHUNK_ID = re.compile(
    r"(?P<source>[A-Za-z0-9._-]{1,100})-v(?P<version>[1-9][0-9]{0,9})-[0-9]{3}"
)
LIVE_REFERENCE = {
    "weather": re.compile(r"live-newark-weather-[a-f0-9]{12}"),
    "census": re.compile(r"live-newark-census-[12][0-9]{3}-[a-f0-9]{12}"),
}
FEED_TITLES = {
    "treasury": "U.S. Treasury debt reading",
    "world_debt": "World government debt estimate",
    "census": "Newark and nearby cities, in Census estimates",
    "weather": "Newark model weather and dated forecast",
    "council": "Selected Newark council records",
}
STATE_LABELS = {
    "ok": "Latest available reading",
    "stale": "Successful check overdue",
    "unavailable": "No saved reading",
    "error": "Source check failed",
    "not_configured": "No saved reading",
}
RECORD_LIMITS = (
    "This is a selected saved record, not full minutes, voting history "
    "or a complete calendar.",
    "A schedule or agenda listing does not establish occurrence, "
    "a vote or final passage.",
    "Only the current source version and its passages are retained here.",
)


def _official_url(value):
    if (
        not civic_store.official_source_url(value)
        or len(value) > 2400
        or any(ord(character) < 33 for character in value)
    ):
        return False
    parsed = urlsplit(value)
    return parsed.hostname != "webapi.legistar.com" or (
        re.fullmatch(r"/v1/newark/(?:events|eventitems)/[1-9][0-9]*", parsed.path)
        and not parsed.query
        and not parsed.fragment
    )


def _version(value):
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 1 <= value <= 2147483647
    )


def _live_identifier(source):
    identifier = source.get("identifier")
    if identifier in civic_live.MANIFEST:
        return identifier
    identity = source.get("source_id", "")
    kind = source.get("kind") or source.get("metadata", {}).get("kind")
    if kind == "weather" and identity == "live-newark-weather":
        return "weather"
    if (
        kind == "census"
        and isinstance(identity, str)
        and re.fullmatch(r"live-newark-census-[12][0-9]{3}", identity)
    ):
        return "census"
    return None


def _feed_page_url(source, identifier):
    chunk = source.get("chunk_id")
    if chunk is not None and (
        identifier not in LIVE_REFERENCE
        or not isinstance(chunk, str)
        or not LIVE_REFERENCE[identifier].fullmatch(chunk)
        or not chunk.startswith(str(source.get("source_id", "")) + "-")
    ):
        return None
    query = "?" + urlencode({"reference": chunk}) if chunk else ""
    return f"/sources/feeds/{identifier}{query}"


def _record_page_url(source):
    identity, version, chunk = (
        source.get("source_id"),
        source.get("version"),
        source.get("chunk_id"),
    )
    if (
        not isinstance(identity, str)
        or not SOURCE_ID.fullmatch(identity)
        or identity in {".", ".."}
        or not _official_url(source.get("url") or source.get("source_url"))
    ):
        return None
    if version is not None and not _version(version):
        return None
    query = {}
    if version is not None:
        query["version"] = version
    if chunk is not None:
        match = CHUNK_ID.fullmatch(chunk) if isinstance(chunk, str) else None
        if (
            not match
            or match["source"] != identity
            or not _version(int(match["version"]))
        ):
            return None
        query["chunk"] = chunk
    suffix = "?" + urlencode(query) if query else ""
    return f"/sources/records/{identity}{suffix}"


def source_page_url(source):
    """Build only internal record/feed paths from bounded public citation fields."""
    if isinstance(source, str):
        return f"/sources/feeds/{source}" if source in civic_live.MANIFEST else None
    if not isinstance(source, dict):
        return None
    try:
        identifier = _live_identifier(source)
    except (TypeError, AttributeError):
        return None
    return (
        _feed_page_url(source, identifier) if identifier else _record_page_url(source)
    )


def _scalar(value):
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (str, int)):
        return str(value)[:600]
    return None


def _facts(metadata):
    result = []
    for key, label in (
        ("meeting_date", "Scheduled date"),
        ("meeting_time", "Scheduled time"),
        ("timezone", "Time zone"),
        ("location", "Location"),
        ("agenda_status", "Agenda publication status"),
        ("agenda_stage", "Agenda stage for the meeting date"),
        ("agenda_number", "Agenda number"),
        ("minutes_page", "Final minutes PDF page"),
        ("matter_file", "Agenda file"),
        ("matter_type", "Record type"),
        ("matter_status", "Reported matter status"),
        ("fiscal_year", "Fiscal year"),
        ("year", "Source year"),
        ("status", "Document status"),
        ("pdf_page", "PDF page"),
        ("printed_page_label", "Printed page label"),
    ):
        value = _scalar(metadata.get(key))
        if value:
            result.append({"label": label, "value": value})
    return result


def _profile_item(record, stage_record, meeting_date):
    url = source_page_url(record)
    if not url:
        return None
    details = record["metadata"]
    stage = stage_record["metadata"]
    return {
        "source_id": record["source_id"],
        "file_number": _scalar(details.get("matter_file")) or "Not supplied",
        "title": record["title"],
        "record_type": _scalar(details.get("matter_type")) or "Agenda item",
        "agenda_stage": (
            _scalar(stage.get("agenda_stage"))
            if meeting_date and stage.get("meeting_date") == meeting_date
            else None
        ),
        "status": _scalar(details.get("matter_status")) or "Not supplied",
        "url": url,
        "version": record["version"],
    }


def _meeting_profile(source, linked, stages):
    metadata = source["metadata"]
    if metadata.get("kind") != "meeting":
        return None
    media = civic_meeting_media.for_source(source)
    items = [
        item
        for record in linked
        if (
            item := _profile_item(
                record,
                stages.get(record["source_id"], record),
                metadata.get("meeting_date"),
            )
        )
        is not None
    ]
    schedule = [
        value
        for key in ("meeting_date", "meeting_time", "timezone", "location")
        if (value := _scalar(metadata.get(key)))
    ]
    summary = (
        "Saved schedule: " + " · ".join(schedule) + "."
        if schedule
        else ("No schedule details are supplied in this saved meeting record.")
    )
    if agenda_state := _scalar(metadata.get("agenda_status")):
        summary += " Agenda publication status: " + agenda_state + "."
    if items:
        summary += (
            " Selected saved topics: "
            + "; ".join(
                item["title"][:140]
                + ("…" if len(item["title"]) > 140 else "")
                + (
                    f" (agenda stage: {item['agenda_stage']})"
                    if item["agenda_stage"]
                    else ""
                )
                for item in items[:2]
            )
            + "."
        )
        if len(items) > 2:
            summary += f" {len(items) - 2} more selected items are shown below."
    else:
        summary += " No selected linked agenda topics are saved here."
    return {
        "source_id": source["source_id"],
        "source_version": source["version"],
        "agenda_status": agenda_state or "Not supplied in the saved record",
        "minutes_status": (media or {}).get("minutes_status")
        or _scalar(metadata.get("minutes_status"))
        or "Not supplied in the saved record",
        "items": items,
        "summary": summary,
        "briefing_url": "/briefings?"
        + urlencode({"meeting": source["source_id"]})
        + "#briefing-create",
        "media": media,
    }


def _read_stages(connection, items):
    by_stage_id = {
        identifier: row
        for row in items
        if (identifier := civic_store.agenda_stage_source_id(row["source_id"]))
    }
    if not by_stage_id:
        return {}
    placeholders = ",".join("?" for _ in by_stage_id)
    rows = connection.execute(
        "SELECT source_id,title,url,version,metadata FROM civic_sources "
        f"WHERE source_id IN ({placeholders})",
        tuple(by_stage_id),
    )
    stages = {}
    for row in rows:
        stage = source_row(row)
        item = by_stage_id[stage["source_id"]]
        if civic_store.agenda_stage_matches(item, stage):
            stages[item["source_id"]] = stage
    return stages


def _read_record(database, source_id, *, with_evidence=False):
    if not with_evidence and (
        schedule := civic_schedule_answer.document_cards(source_id)
    ):
        return schedule[0], schedule, [], {}
    try:
        with civic_store.read_snapshot(database) as connection:
            if connection is None:
                return None
            source = source_row(
                connection.execute(
                    "SELECT * FROM civic_sources WHERE source_id=?", (source_id,)
                ).fetchone()
            )
            if source is None or not isinstance(source["metadata"], dict):
                return None
            chunks = [
                dict(item)
                for item in connection.execute(
                    "SELECT chunk_id,heading,text,version FROM civic_chunks "
                    "WHERE source_id=? AND version=? ORDER BY ordinal LIMIT 100",
                    (source_id, source["version"]),
                )
            ]
            linked = []
            event_id = source["metadata"].get("event_id")
            if (
                source["metadata"].get("kind") == "meeting"
                and isinstance(event_id, int)
                and not isinstance(event_id, bool)
                and event_id > 0
            ):
                for item in connection.execute(
                    "SELECT source_id,title,url,version,metadata FROM civic_sources "
                    "WHERE json_extract(metadata,'$.kind')='agenda_item' "
                    "AND json_extract(metadata,'$.event_id')=? "
                    "ORDER BY source_id LIMIT 25",
                    (event_id,),
                ):
                    linked.append(source_row(item))
            stages = _read_stages(connection, [*linked, source])
            if with_evidence:
                evidence = civic_store.context_chunks(
                    connection, [source_id, *(row["source_id"] for row in linked)]
                )
                evidence.extend(
                    civic_store.context_chunks(
                        connection, [row["source_id"] for row in stages.values()]
                    )
                )
                return source, chunks, linked, stages, evidence
            return source, chunks, linked, stages
    except (sqlite3.Error, ValueError, OSError):
        return None


def meeting_context(database, source_id):
    """Share the reader's public snapshot and profile with free meeting answers."""
    if not isinstance(source_id, str) or not re.fullmatch(
        r"newark-meeting-[1-9][0-9]{0,12}", source_id
    ):
        return None
    saved = _read_record(database, source_id, with_evidence=True)
    if saved is None:
        return None
    source, _, linked, stages, evidence = saved
    if source["metadata"].get("kind") != "meeting" or not _official_url(source["url"]):
        return None
    profile = _meeting_profile(source, linked, stages)
    cards, size = [], 0
    truncated = False
    for card in civic_assistant.answer_source_cards(
        row for row in evidence if _official_url(row["url"])
    ):
        encoded = json.dumps(card, ensure_ascii=False).encode("utf-8")
        if size + len(encoded) > 32_000:
            truncated = True
            continue
        cards.append(card)
        size += len(encoded)
    if not cards or cards[0]["source_id"] != source_id:
        return None
    identity = {
        "profile": profile,
        "cards": [
            {key: value for key, value in card.items() if key != "fetched_at"}
            for card in cards
        ],
    }
    signature = hashlib.sha256(
        json.dumps(identity, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {
        "profile": profile,
        "cards": cards,
        "truncated": truncated,
        "signature": signature,
    }


def _related_stage(stage):
    url = source_page_url(stage) if stage else None
    return [{"title": stage["title"], "url": url}] if url else []


def record_view(database, source_id, *, version=None, chunk=None):
    """Resolve one consistent current record; never reconstruct a deleted version."""
    if (
        not isinstance(source_id, str)
        or not SOURCE_ID.fullmatch(source_id)
        or source_id in {".", ".."}
    ):
        raise ValueError("Choose a valid saved source record.")
    match = CHUNK_ID.fullmatch(chunk) if isinstance(chunk, str) else None
    if version is not None and not _version(version):
        raise ValueError("Choose a valid source version.")
    if chunk is not None and (
        not match or match["source"] != source_id or not _version(int(match["version"]))
    ):
        raise ValueError("Choose a passage belonging to this source record.")
    saved = _read_record(database, source_id)
    if saved is None:
        return None
    source, passages, linked, stages = saved
    if not _official_url(source.get("url")) or not _version(source.get("version")):
        return None
    exact = (
        (version is None or version == source["version"])
        and (not match or int(match["version"]) == source["version"])
        and (chunk is None or any(row["chunk_id"] == chunk for row in passages))
    )
    kind = source["metadata"].get("kind")
    meeting = _meeting_profile(source, linked, stages)
    overview = (
        meeting["summary"]
        if meeting
        else {
            "council_schedule": (
                "Published meeting dates and standing rules help identify the next "
                "scheduled session. A newer notice from the City Clerk can change "
                "a date, time or location."
            ),
            "agenda_item": (
                "A selected council agenda item. The reported matter status may "
                "reflect a later update. Consult the dated agenda for the stage."
            ),
            "agenda_stage": (
                "This saved agenda stage applies to the listed meeting date. "
                "The agenda listing alone does not prove a vote or final passage."
            ),
            "meeting_speakers": (
                "These are selected speaker identifications explicitly recorded in "
                "the final minutes for this meeting."
            ),
            "budget": (
                "A selected saved budget extract with its source year, document status "
                "and PDF page preserved. An introduced budget "
                "does not establish adoption."
            ),
        }.get(
            kind,
            "A selected public source record. "
            "The passages below reproduce the saved evidence.",
        )
    )
    for passage in passages:
        passage["selected"] = exact and passage["chunk_id"] == chunk
    return {
        "category": {
            "budget": "Budget extract",
            "meeting": "Council record",
            "agenda_item": "Council record",
            "agenda_stage": "Council record",
            "council_schedule": "Council schedule",
            "meeting_speakers": "Council minutes evidence",
        }.get(kind, "Saved public record"),
        "title": source["title"],
        "overview": overview,
        "official_url": source["url"],
        "official_label": "Open the original official record",
        "source_id": source_id,
        "current_version": source["version"],
        "fetched_at": source["fetched_at"],
        "source_updated_at": source.get("source_updated_at"),
        "facts": _facts(source["metadata"]),
        "tables": [],
        "passages": passages,
        "limits": RECORD_LIMITS,
        "citation_requested": version is not None or chunk is not None,
        "citation_exact": exact,
        "requested_version": version or (int(match["version"]) if match else None),
        "requested_reference": chunk,
        "status_label": "Current saved version",
        "available": True,
        "related": _related_stage(stages.get(source_id)),
        "meeting": meeting,
    }


def _table(caption, columns, rows):
    return {"caption": caption, "columns": columns, "rows": rows}


def _metric(metric, formatter, *, margin_formatter=None):
    values = []
    for name in ("estimate", "moe"):
        annotation = metric.get(name + "_annotation")
        render = margin_formatter if name == "moe" and margin_formatter else formatter
        values.append(
            f"Not reported ({annotation})" if annotation else render(metric.get(name))
        )
    return values


def _percentage_points(value):
    return (
        civic_live_format.number(value) + " percentage points"
        if value is not None
        else "Not reported"
    )


def _feed_tables(identifier, data):
    if not data:
        return []
    if identifier == "treasury":
        return [
            _table(
                "Treasury record · " + data["record_date"],
                ["Measure", "USD"],
                [
                    [
                        "Total public debt outstanding",
                        civic_live_format.money(data["total_usd"]),
                    ],
                    [
                        "Debt held by the public",
                        civic_live_format.money(data["held_by_public_usd"]),
                    ],
                    [
                        "Intragovernmental holdings",
                        civic_live_format.money(data["intragovernmental_usd"]),
                    ],
                ],
            )
        ]
    if identifier == "world_debt":
        rows = [[str(data["year"]), "Estimate", data["ratio_pct_gdp"] + "%"]]
        if data["forecast"]:
            forecast = data["forecast"]
            rows.append(
                [str(forecast["year"]), "Projection", forecast["ratio_pct_gdp"] + "%"]
            )
        return [
            _table(
                data["vintage"],
                ["Year", "Classification", "Gross government debt / GDP"],
                rows,
            )
        ]
    if identifier == "census":
        tables = []
        for field, title, formatter in (
            ("population", "Population estimate (people)", civic_live_format.number),
            (
                "median_household_income",
                f"Median household income ({data['year']} inflation-adjusted USD)",
                civic_live_format.money,
            ),
            ("poverty_pct", "Poverty rate (%)", civic_live_format.percent),
            (
                "poverty_universe",
                "People for whom poverty status is determined",
                civic_live_format.number,
            ),
        ):
            tables.append(
                _table(
                    title,
                    ["City", "Estimate", "90% margin of error"],
                    [
                        [
                            city["name"],
                            *_metric(
                                city[field],
                                formatter,
                                margin_formatter=(
                                    _percentage_points
                                    if field == "poverty_pct"
                                    else None
                                ),
                            ),
                        ]
                        for city in data["cities"]
                    ],
                )
            )
        return tables
    if identifier == "weather":
        current = data["current"]
        rows = [
            [label, current[key] + unit if current[key] is not None else "Not reported"]
            for key, label, unit in (
                ("temperature_f", "Temperature", "°F"),
                ("apparent_temperature_f", "Feels like", "°F"),
                ("wind_mph", "Wind speed", " mph"),
                ("precipitation_in", "Precipitation", " in"),
            )
        ]
        return [
            _table(
                "Model conditions · " + current["condition"],
                ["Measure", "Reading"],
                rows,
            ),
            _table(
                "Dated forecast · America/New_York",
                ["Date", "Condition", "High / low °F", "Rain chance"],
                [
                    [
                        day["date"],
                        day["condition"],
                        civic_live_format.number(day["high_f"])
                        + " / "
                        + civic_live_format.number(day["low_f"]),
                        civic_live_format.percent(day["rain_chance_pct"]),
                    ]
                    for day in data["forecast"]
                ],
            ),
        ]
    return [
        _table(
            "Selected imported IDs",
            ["Collection", "Saved source IDs"],
            [
                [label, ", ".join(data[key]) or "None saved"]
                for key, label in (
                    ("recent_ids", "Recent meetings"),
                    ("upcoming_ids", "Upcoming listings"),
                    ("agenda_ids", "Selected agenda items"),
                )
            ],
        )
    ]


def _live_passages(identifier, source):
    # Reuse the pure evidence renderers on ONE cache snapshot so citation hashes
    # cannot accidentally mix a newly refreshed cache with the displayed tables.
    if identifier == "weather":
        return civic_assistant.cached_source_cards(source, kind="weather")
    if identifier == "census":
        return [
            row
            for compare in civic_assistant.COMPARISONS
            for row in civic_assistant.cached_source_cards(
                source, kind="census", compare_city=compare
            )
        ]
    return []


def feed_view(database, identifier, *, reference=None):
    """Read one fixed public cache entry and recheck supported citation text hashes."""
    if identifier not in civic_live.MANIFEST:
        return None
    if reference is not None and (
        identifier not in LIVE_REFERENCE
        or not isinstance(reference, str)
        or not LIVE_REFERENCE[identifier].fullmatch(reference)
    ):
        raise ValueError("Choose a valid citation for this saved data source.")
    snapshot = civic_live.snapshot(database)
    source = snapshot["sources"][identifier]
    candidates = _live_passages(identifier, source)
    matched = next((row for row in candidates if row["chunk_id"] == reference), None)
    passages = [matched] if matched else []
    limits = {
        "treasury": (
            "A prior-business-day U.S. Treasury reading, "
            "not a live debt ticker or Newark city debt."
        ),
        "world_debt": (
            "An IMF annual world estimate; projections are separate. "
            "This is a ratio to GDP, not a global dollar debt total."
        ),
        "census": (
            "ACS survey estimates with 90% margins of error; not live population "
            "headcounts. Arithmetic differences do not establish "
            "statistical significance."
        ),
        "weather": (
            "Open-Meteo model output, not station observations or an official alert "
            "service. Forecasts belong to their exact displayed dates."
        ),
        "council": (
            "Selected imported records, not a complete calendar, full minutes, "
            "voting history or evidence that an item passed."
        ),
    }
    related = []
    if identifier == "council":
        records = [
            snapshot["coverage"]["next_meeting"],
            *snapshot["coverage"]["agenda_items"],
        ]
        related = [
            {"title": row["title"], "url": source_page_url(row)}
            for row in records
            if row and source_page_url(row)
        ]
    return {
        "category": "Saved public data",
        "title": FEED_TITLES[identifier],
        "overview": (
            "A structured overview of the current saved reading. Its reference period "
            "and last successful fetch are different dates."
        ),
        "official_url": civic_live.MANIFEST[identifier][2],
        "official_label": "Open the publisher’s source",
        "source_id": identifier,
        "current_version": None,
        "fetched_at": source["fetched_at"],
        "source_updated_at": source["source_updated_at"],
        "last_attempt_at": source["last_attempt_at"],
        "as_of": source["as_of"],
        "facts": [
            {"label": "Publication schedule", "value": source["publication_cadence"]},
            {"label": "Our check interval", "value": source["check_interval"]},
        ],
        "tables": _feed_tables(identifier, source["data"]),
        "passages": passages,
        "limits": (
            limits[identifier],
            "Previous cache snapshots are not retained. A changed data or freshness "
            "reference cannot reconstruct an earlier citation.",
        ),
        "citation_requested": reference is not None,
        "citation_exact": matched is not None,
        "requested_version": None,
        "requested_reference": reference,
        "status_label": STATE_LABELS.get(source["status"], "No saved reading"),
        "available": source["available"],
        "message": source["message"] if source["status"] != "ok" else None,
        "related": related,
        "meeting": None,
    }
