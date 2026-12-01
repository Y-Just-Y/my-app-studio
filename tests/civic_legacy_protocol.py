"""TEST-ONLY protocol compatibility for old mutation/citation regression fixtures.

The planner and final Responses envelopes are invented, not provider calls or
model-quality evidence. Real gateway/usage/two-round contracts have separate
transport tests. This adapter still exercises the actual assistant dispatcher,
source guards, final validation and HTTP authorization around each old mock.
"""

import json

from app import civic_ai, security

TEST_USAGE = {"input_tokens": 32, "output_tokens": 16, "total_tokens": 48}


def sign_in_ai(client):
    """Create a real isolated Civic account/session if this test is anonymous."""
    if client.get("/api/me").status_code == 200:
        return
    username, password = "legacy_ai_member", "isolated legacy AI fixture passphrase"
    security.signup(client.app.state.settings, username, password)
    token = client.get("/api/csrf").json()["csrf_token"]
    response = client.post(
        "/api/login",
        json={"username": username, "password": password},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200


def install_legacy_protocol(monkeypatch):
    """Adapt the generate_answer mock installed by each legacy regression test."""

    def generate_response(payload, *, transport=None):
        assert transport is None, "Legacy protocol adapter makes no HTTP request."
        assert payload["parallel_tool_calls"] is False
        user = next(item for item in payload["input"] if item.get("role") == "user")
        question = json.loads(user["content"])["question"]
        if payload["tool_choice"] == "required":
            assert len(payload["tools"]) == 1
            assert payload["tools"][0]["name"] == "read_newark_context"
            assert payload["tools"][0]["strict"] is True
            return {
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "name": "read_newark_context",
                        "call_id": "legacy-fixture-context",
                        "arguments": json.dumps(
                            {
                                "topic": "records",
                                "query": question,
                                "meeting_id": None,
                                "compare_city": "none",
                            }
                        ),
                    }
                ],
                "usage": dict(TEST_USAGE),
            }
        assert payload["tool_choice"] == "none"
        output = next(
            item
            for item in payload["input"]
            if item.get("type") == "function_call_output"
        )
        chunks = json.loads(output["output"])["source_passages"]
        result = civic_ai.generate_answer(question, chunks)
        body = {
            key: result[key]
            for key in ("answer", "citation_ids", "insufficient_evidence")
        }
        return {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(body)}],
                }
            ],
            "usage": dict(TEST_USAGE),
        }

    monkeypatch.setattr(civic_ai, "generate_response", generate_response)
