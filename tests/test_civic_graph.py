"""Keep graph edges tied to current public source versions and dated occurrences."""

import pytest

from app import civic_graph, civic_store


def _document(source_id, **metadata):
    return {
        "source_id": source_id,
        "heading": "Saved council evidence",
        "title": source_id,
        "url": "https://newark.legistar.com/MeetingDetail.aspx",
        "text": "Selected meeting or agenda item metadata for civic graph tests.",
        "fetched_at": "2026-12-08T12:00:00Z",
        "metadata": metadata,
    }


def _meeting(event, day):
    return _document(
        f"newark-meeting-{event}", kind="meeting", event_id=event, meeting_date=day
    )


def _item(item_id, event, day, matter_id=9123, file_number="26-1443"):
    return _document(
        f"newark-agenda-{item_id}",
        kind="agenda_item",
        event_id=event,
        meeting_date=day,
        matter_id=matter_id,
        matter_file=file_number,
        matter_status="Adopted",
    )


def _stage(day="2026-11-24"):
    stage = _document(
        "newark-agenda-stage-800",
        kind="agenda_stage",
        event_id=600,
        meeting_date=day,
        matter_file="26-1443",
        agenda_stage="First Reading",
        agenda_number="6F-a",
        agenda_stage_source_url="https://newark.legistar.com/MeetingDetail.aspx",
        agenda_item_source_id="newark-agenda-800",
    )
    return stage


@pytest.fixture
def graph_database(tmp_path):
    database = tmp_path / "civic.sqlite3"
    civic_store.upsert_documents(
        database,
        [
            _meeting(600, "2026-11-24"),
            _item(800, 600, "2026-11-24"),
            _stage(),
            _meeting(601, "2026-12-05"),
            _item(801, 601, "2026-12-05"),
            _item(802, 601, "2026-11-24", 9124),  # Event and date disagree.
            _item(803, 600, "2026-11-24", 9001, "26-8630"),
        ],
    )
    return database


def test_exact_file_parser_preserves_order_and_never_matches_a_date():
    assert civic_graph.file_numbers("26-1443, 2026-11-24, 26-1443, 26-411") == (
        "26-1443",
        "26-411",
    )


def test_two_dated_occurrences_keep_their_distinct_stage_and_sources(graph_database):
    original = graph_database.read_bytes()
    result = civic_graph.ordinance_context(graph_database, "26-1443")
    late, early = result["occurrences"]
    assert not result["ambiguous"] and not result["truncated"]
    assert (late["meeting_date"], late["agenda_stage"]) == ("2026-12-05", None)
    assert (early["meeting_date"], early["agenda_stage"]) == (
        "2026-11-24",
        "First Reading",
    )
    assert early["agenda_number"] == "6F-a"
    assert set(early["citation_ids"]) == {
        "newark-agenda-800-v1-001",
        "newark-meeting-600-v1-001",
        "newark-agenda-stage-800-v1-001",
    }
    assert "newark-agenda-802-v1-001" not in {
        row["chunk_id"] for row in result["source_passages"]
    }
    matches = civic_graph.ordinance_context(
        graph_database, "26-1443", meeting_source_id="newark-meeting-601"
    )
    assert matches["occurrences"] == [late]
    assert civic_graph.ordinance_context(graph_database, "26-9999") is None
    assert graph_database.read_bytes() == original


def test_conflicting_same_file_ids_are_not_combined(graph_database):
    civic_store.upsert_documents(
        graph_database,
        [_meeting(602, "2026-12-07"), _item(804, 602, "2026-12-07", 9124)],
    )
    result = civic_graph.ordinance_context(graph_database, "26-1443")
    assert result["ambiguous"]
    assert not result["occurrences"] and not result["source_passages"]


def test_expansion_returns_connected_current_sources_under_a_hard_budget(
    graph_database,
):
    seeds = civic_store.get_chunks(graph_database, ["newark-agenda-800-v1-001"])
    extra = civic_graph.expand(graph_database, seeds, max_extra=2)
    assert {row["source_id"] for row in extra} == {
        "newark-meeting-600",
        "newark-agenda-stage-800",
    }
    assert [
        edge["relation"] for edge in civic_graph.relationships([*seeds, *extra])
    ] == [
        "listed_at",
        "stage_documented_by",
    ]
    rows = civic_graph.ordinance_context(graph_database, "26-1443")["source_passages"]
    edges = civic_graph.relationships(rows)
    assert "same_matter" in {edge["relation"] for edge in edges}
    assert all(
        set(edge["evidence_chunk_ids"]) <= {row["chunk_id"] for row in rows}
        for edge in edges
    )
    explicit = civic_graph.expand(graph_database, [], question="File 26-1443")
    assert len(explicit) == 3
    assert "newark-agenda-801" in {row["source_id"] for row in explicit}
    assert not civic_graph.expand(graph_database, [], question="File 26-9999")


def test_replaced_stage_becomes_unknown_in_current_graph(graph_database):
    civic_store.upsert_documents(graph_database, [_stage("2026-12-05")])
    result = civic_graph.ordinance_context(graph_database, "26-1443")
    assert all(link["agenda_stage"] is None for link in result["occurrences"])
    assert "stage_documented_by" not in {
        edge["relation"]
        for edge in civic_graph.relationships(result["source_passages"])
    }


def test_explicit_date_applies_before_the_occurrence_limit(graph_database):
    civic_store.upsert_documents(
        graph_database,
        [
            row
            for event, day in ((604, "2026-12-06"), (605, "2026-12-07"))
            for row in (_meeting(event, day), _item(event + 200, event, day))
        ],
    )
    overall = civic_graph.ordinance_context(graph_database, "26-1443")
    assert len(overall["occurrences"]) == civic_graph.MAX_OCCURRENCES
    assert overall["truncated"]
    result = civic_graph.ordinance_context(
        graph_database, "26-1443", date_fields={"year": 2026, "month": 11, "day": 24}
    )
    assert [row["meeting_date"] for row in result["occurrences"]] == ["2026-11-24"]
    assert not result["truncated"]
