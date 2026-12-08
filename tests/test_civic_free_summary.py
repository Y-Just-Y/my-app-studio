"""A shorter saved answer still accounts for each cited agenda item."""

from app import civic_followup
from app.civic_meeting_answer import LIMIT


def test_summary_keeps_all_topics_scopes_and_dated_stages_from_a_saved_thread():
    rows = [
        {"chunk_id": "event-12", "kind": "meeting"},
        {"chunk_id": "road-v2", "kind": "agenda_item"},
        {"chunk_id": "plan-v1", "kind": "agenda_item"},
        {"chunk_id": "stage-v1", "kind": "agenda_stage"},
    ]
    prior = {
        "answer": (
            "The saved agenda for December 2, 2026 includes these items.\n"
            "• Ordinance 26-1538 on establishing private roads for 911.\n"
            "• Ordinance 26-1613 on adopting the plan for Block 5090, Lot 44.01."
            " Agenda stage: First Reading.\n" + LIMIT
        ),
        "citation_ids": [row["chunk_id"] for row in rows],
        "sources": [*rows, {"chunk_id": "unrelated", "kind": "agenda_item"}],
    }
    result = civic_followup.answer("Can you summarize that?", {"result": prior})
    assert len(result["answer"]) < len(prior["answer"])
    for fact in (
        "December 2, 2026",
        "26-1538",
        "private roads",
        "911",
        "26-1613",
        "Block 5090",
        "44.01",
        "First Reading",
        "does not confirm",
    ):
        assert fact in result["answer"]
    assert result["citation_ids"] == prior["citation_ids"]
    assert result["sources"] == rows and result["model"] is None
    again = civic_followup.answer("Summarize that again", {"result": result})
    assert again["answer"] == result["answer"]


def test_free_recap_of_prior_prose_keeps_each_named_file_and_qualification():
    previous = (
        "The meeting was scheduled for December 2. "
        "Ordinance 26-1538 addressed roadways. "
        "Ordinance 26-1613 concerned Block 5090. "
        "An agenda does not by itself prove an item passed."
    )
    text = civic_followup._shorten(previous, [{"kind": "agenda_item"}])
    assert "26-1538 addressed roadways" in text
    assert "26-1613 concerned Block 5090" in text
    assert "does not by itself prove" in text
