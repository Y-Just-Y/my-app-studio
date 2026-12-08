"""Paid rewrite contract for distinct agenda files and their own cited evidence."""

from copy import deepcopy
import json
import re

import pytest

from app import civic_ai, civic_followup


def source(kind, identifier, title, number=None):
    metadata = {"kind": kind, "event_id": 104, "meeting_date": "2026-12-02"}
    if number:
        metadata["matter_file"] = number
    return {
        "chunk_id": identifier + "-v1-001",
        "kind": kind,
        "metadata": metadata,
        "title": title,
        "text": title,
    }


meeting = source("meeting", "newark-meeting-104", "Dated municipal meeting agenda")
roads = source(
    "agenda_item", "newark-agenda-205", "Private roadway addresses", "26-1538"
)
plan = source("agenda_item", "newark-agenda-206", "Block 5090 redevelopment", "26-1613")
other = source("agenda_item", "newark-agenda-207", "Separate topic", "26-2000")
turn = {
    "result": {
        "answer": "The December 2 agenda lists private roads (26-1538) and "
        "Block 5090 redevelopment (26-1613). An agenda alone cannot establish passage.",
        "sources": [meeting, roads, plan, other],
        "citation_ids": [row["chunk_id"] for row in (meeting, roads, plan)],
    }
}
complete = {
    "agenda": {
        "26-1538": {
            "text": "Private roadway addresses.",
            "citation_id": roads["chunk_id"],
        },
        "26-1613": {
            "text": "A redevelopment plan for Block 5090.",
            "citation_id": plan["chunk_id"],
        },
    },
}


def summarize(monkeypatch, reply, prior=turn):
    requests = []

    def provider(payload):
        requests.append(payload)
        return {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(reply)}],
                }
            ],
        }

    monkeypatch.setattr(civic_ai, "generate_response", provider)
    try:
        return (
            civic_followup.answer("Can you summarize that?", prior, use_ai=True),
            requests,
        )
    finally:
        assert len(requests) == 1


def test_generated_agenda_summary_keeps_each_file_and_current_prior_citation(
    monkeypatch,
):
    answer, (request,) = summarize(monkeypatch, complete)
    assert answer["model"] and answer["mode"] == "ai"
    assert answer["retrieval"] == "previous_answer"
    assert "26-1538" in answer["answer"] and "26-1613" in answer["answer"]
    assert "Private roadway" in answer["answer"] and "Block 5090" in answer["answer"]
    assert (
        "December 2, 2026" in answer["answer"] and "vote or passage" in answer["answer"]
    )
    assert answer["citation_ids"] == turn["result"]["citation_ids"]
    assert [row["chunk_id"] for row in answer["sources"]] == answer["citation_ids"]
    structure = request["text"]["format"]["schema"]["properties"]
    assert set(structure) == {"agenda"}
    fields = structure["agenda"]
    assert fields["required"] == list(complete["agenda"])
    for file, point in complete["agenda"].items():
        assert fields["properties"][file]["properties"]["citation_id"]["enum"] == [
            point["citation_id"]
        ]
        pattern = fields["properties"][file]["properties"]["text"]["pattern"]
        assert re.fullmatch(pattern, "Private right-of-way access along I-280")
        assert not re.fullmatch(pattern, f"Private roadways ({point['citation_id']})")
        assert not re.fullmatch(pattern, " ".join(["word"] * 13))
    assert other["chunk_id"] not in json.dumps(request)
    assert len(answer["answer"].splitlines()) == 4
    assert answer["answer"].count("26-1538") == answer["answer"].count("26-1613") == 1


@pytest.mark.parametrize(
    "failure",
    [
        "missing",
        "swapped",
        "wrong_file",
        "extra_file",
        "extra_swapped",
        "empty",
        "untrusted_url",
        "extra_long",
        "raw_source_id",
        "raw_chunk_id",
        "repeated_file",
    ],
)
def test_damaged_model_output_never_gains_a_server_supplied_agenda_citation(
    monkeypatch, failure
):
    reply = deepcopy(complete)
    point = reply["agenda"]["26-1538"]
    if failure == "missing":
        del reply["agenda"]["26-1613"]
    elif failure == "swapped":
        point["citation_id"] = plan["chunk_id"]
    elif failure == "wrong_file":
        point["text"] = "26-1613 covers roadway addresses."
    elif failure in {"extra_file", "extra_swapped"}:
        number = "26-2000" if failure == "extra_file" else "26-1613"
        reply["points"] = [
            {"text": f"Another item was {number}.", "citation_id": roads["chunk_id"]}
        ]
    elif failure == "empty":
        point["text"] = " "
    elif failure == "extra_long":
        point["text"] = (
            "This ordinance would establish new private roadway addresses as part of an ongoing city project."
        )
    elif failure == "raw_source_id":
        point["text"] = "Private roadway addresses (newark-agenda-205)."
    elif failure == "raw_chunk_id":
        point["text"] = "Private roadway addresses (file: newark-agenda-205-v1-001)."
    elif failure == "repeated_file":
        point["text"] = "Ordinance 26-1538 adds roadway addresses."
    else:
        point["text"] = "Read details at https://unexpected.example"
    with pytest.raises(civic_ai.ModelServiceError):
        summarize(monkeypatch, reply)


def test_model_can_abstain_without_citations_or_a_second_charge(monkeypatch):
    answer, _ = summarize(monkeypatch, {"agenda": None})
    assert answer["insufficient_evidence"] and not answer["citation_ids"]
    assert not answer["sources"]


def test_dated_agenda_stage_keeps_its_own_evidence_in_file_rewrite(monkeypatch):
    stage = source(
        "agenda_stage", "newark-agenda-stage-205", "First Reading", "26-1538"
    )
    prior = deepcopy(turn)
    prior["result"]["answer"] += " The 26-1538 item was listed under First Reading."
    prior["result"]["sources"].append(stage)
    prior["result"]["citation_ids"].append(stage["chunk_id"])
    reply = deepcopy(complete)
    reply["points"] = [
        {
            "text": "26-1538 was listed for First Reading.",
            "citation_id": stage["chunk_id"],
        }
    ]
    result, (request,) = summarize(monkeypatch, reply, prior)
    assert {"points", "agenda"} == set(
        request["text"]["format"]["schema"]["properties"]
    )
    assert (
        "First Reading" in result["answer"]
        and stage["chunk_id"] in result["citation_ids"]
    )
    reply["points"][0]["text"] = "26-1613 was listed for First Reading."
    with pytest.raises(civic_ai.ModelServiceError):
        summarize(monkeypatch, reply, prior)
