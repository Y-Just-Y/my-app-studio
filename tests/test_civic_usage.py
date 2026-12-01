"""Offline atomic web-budget and gateway regressions; no real API calls or keys."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import threading
from uuid import uuid4

import anyio
import httpx
import pytest
from starlette.concurrency import run_in_threadpool

from app import civic_ai, civic_usage as usage

NOW = datetime(2026, 12, 1, 5, tzinfo=timezone.utc).timestamp()
ACCOUNT = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
CLIENT = "a" * 64
FINGERPRINT = "b" * 64
TEST_KEY = "offline-civic-budget-placeholder-not-a-real-api-key"
PAYLOAD = {
    "model": "gpt-5-mini",
    "input": "Controlled public evidence",
    "max_output_tokens": 128,
}


@pytest.fixture(autouse=True)
def fake_configuration(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", TEST_KEY)
    monkeypatch.setenv("OPENAI_CHAT_MODEL", "gpt-5-mini")
    monkeypatch.setenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")


@pytest.fixture(name="ledger")
def fixture_ledger(tmp_path):
    database = tmp_path / "civic.sqlite3"
    usage.initialize(database)
    return database


def _scope(database, **changes):
    values = {
        "account_id": ACCOUNT,
        "client_id": CLIENT,
        "request_token": str(uuid4()),
        "purpose": "chat",
        "fingerprint": FINGERPRINT,
        "now": NOW,
    }
    values.update(changes)
    return usage.request_scope(database, **values)


def _rows(database, table):
    with sqlite3.connect(database.with_name("civic-limits.sqlite3")) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM " + table)]


def _known_call(endpoint="/responses", total=50):
    with usage.gateway_call(endpoint, PAYLOAD) as reservation:
        value = {"input_tokens": total, "output_tokens": 0, "total_tokens": total}
        if endpoint == "/embeddings":
            value = {"prompt_tokens": total, "total_tokens": total}
        usage.settle(reservation, {"usage": value})
    return reservation


def _raw_response(*, valid=True, include_usage=True):
    body = {
        "answer": "Controlled saved-source answer.",
        "citation_ids": ["public-v1-001" if valid else "foreign-id"],
        "insufficient_evidence": False,
    }
    result = {
        "id": "resp_offline",
        "status": "completed",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": json.dumps(body)}],
            }
        ],
    }
    if include_usage:
        result["usage"] = {
            "input_tokens": 100,
            "output_tokens": 50,
            "total_tokens": 150,
            "output_tokens_details": {"reasoning_tokens": 25},
        }
    return result


def _chunks():
    return [
        {
            "chunk_id": "public-v1-001",
            "text": "Controlled public source passage.",
            "title": "Controlled public source",
            "heading": "Public record",
        }
    ]


def _transport(response, requests):
    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=response)

    return httpx.MockTransport(handler)


def test_initialization_preserves_legacy_counters_and_uses_existing_private_file(
    tmp_path,
):
    database = tmp_path / "civic.sqlite3"
    path = database.with_name("civic-limits.sqlite3")
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE request_limits(bucket TEXT, count INTEGER)")
        connection.execute("INSERT INTO request_limits VALUES('preserved',7)")
    usage.initialize(database)
    usage.initialize(database)
    assert _rows(database, "request_limits") == [{"bucket": "preserved", "count": 7}]
    assert not database.exists()
    assert {p.name for p in tmp_path.iterdir()} == {"civic-limits.sqlite3"}


def test_known_usage_replaces_reservation_and_reasoning_is_not_double_counted(ledger):
    with _scope(ledger):
        with usage.gateway_call("/responses", PAYLOAD) as reservation:
            current = usage.allowance(ledger, account_id=ACCOUNT, now=NOW)
            assert (
                current["tokens_remaining"]
                == usage.ACCOUNT_TOKENS - reservation.reserved_tokens
            )
            usage.settle(
                reservation,
                {
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 50,
                        "total_tokens": 150,
                        "input_tokens_details": {"cached_tokens": 40},
                        "output_tokens_details": {"reasoning_tokens": 25},
                    }
                },
            )
        _known_call("/embeddings", 25)
    allowed = usage.allowance(ledger, account_id=ACCOUNT, now=NOW)
    assert allowed["requests_remaining"] == 9
    assert allowed["tokens_remaining"] == 50_000 - 175
    assert allowed["available"] is True
    assert [row["state"] for row in _rows(ledger, "ai_usage_calls")] == [
        "settled",
        "settled",
    ]


def test_nonce_replay_conflict_and_cross_account_identity_are_persistent(ledger):
    token = str(uuid4())
    with _scope(ledger, request_token=token):
        _known_call()
    usage.initialize(ledger)
    for changes, code in [
        ({}, "replayed"),
        ({"fingerprint": "c" * 64}, "conflict"),
        ({"purpose": "summary"}, "conflict"),
    ]:
        with pytest.raises(usage.BudgetError) as error:
            with _scope(ledger, request_token=token, **changes):
                raise AssertionError("A replay must never execute its body.")
        assert error.value.code == code
    with _scope(ledger, account_id=OTHER, request_token=token):
        _known_call()
    assert len(_rows(ledger, "ai_usage_requests")) == 2


def test_request_limits_are_atomic_persistent_and_client_retry_is_five_minute_window(
    ledger,
):
    for _ in range(5):
        with _scope(ledger):
            pass
    allowed = usage.allowance(ledger, account_id=ACCOUNT, client_id=CLIENT, now=NOW + 1)
    assert allowed["reason"] == "client_limit"
    assert allowed["retry_after_seconds"] == 299
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger):
            pass
    assert (
        error.value.status_code == 429 and error.value.headers["Retry-After"] == "300"
    )
    with _scope(ledger, now=NOW + 300):
        pass
    assert (
        usage.allowance(ledger, account_id=ACCOUNT, now=NOW + 300)["requests_remaining"]
        == 4
    )


def test_account_and_global_request_limits_cannot_be_bypassed_with_more_clients(ledger):
    for index in range(10):
        with _scope(ledger, client_id=hashlib.sha256(str(index).encode()).hexdigest()):
            pass
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger, client_id="d" * 64):
            pass
    assert error.value.code == "request_limit"
    for index in range(20):
        with _scope(
            ledger,
            account_id=str(uuid4()),
            client_id=hashlib.sha256(f"other-{index}".encode()).hexdigest(),
        ):
            pass
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger, account_id=OTHER, client_id="e" * 64):
            pass
    assert error.value.code == "site_limit"
    public = usage.allowance(ledger, account_id=OTHER, now=NOW)
    assert public["requests_remaining"] == 10 and public["tokens_remaining"] == 50_000
    assert public["available"] is False and public["reason"] == "site_limit"
    assert set(public) == {
        "requests_remaining",
        "tokens_remaining",
        "reset_at",
        "available",
        "reason",
        "retry_after_seconds",
    }


@pytest.mark.parametrize("kind", ["response", "embedding"])
def test_per_kind_and_total_call_counts_prevent_an_extra_outbound_call(ledger, kind):
    endpoint = "/responses" if kind == "response" else "/embeddings"
    maximum = 2 if kind == "response" else 1
    with _scope(ledger):
        for _ in range(maximum):
            _known_call(endpoint)
        with pytest.raises(usage.BudgetError) as error:
            _known_call(endpoint)
        assert error.value.code == "call_limit"
        if kind == "response":
            _known_call("/embeddings")
        with pytest.raises(usage.BudgetError):
            _known_call(endpoint)
    assert len(_rows(ledger, "ai_usage_calls")) == (3 if kind == "response" else 1)


def test_parallel_calls_within_one_operation_are_rejected(ledger):
    with _scope(ledger):
        with usage.gateway_call("/responses", PAYLOAD) as reservation:
            with pytest.raises(usage.BudgetError) as error:
                with usage.gateway_call("/embeddings", PAYLOAD):
                    pass
            assert error.value.code == "busy"
            usage.settle(
                reservation, {"usage": {"input_tokens": 10, "output_tokens": 0}}
            )
    assert len(_rows(ledger, "ai_usage_calls")) == 1


@pytest.mark.parametrize("global_limit", [False, True])
def test_token_reservation_blocks_before_network_or_second_call_row(
    ledger, monkeypatch, global_limit
):
    monkeypatch.setattr(
        usage, "GLOBAL_TOKENS" if global_limit else "ACCOUNT_TOKENS", 2000
    )
    with _scope(ledger):
        with usage.gateway_call("/responses", PAYLOAD):
            pass  # Unknown usage retains all.
    first = _rows(ledger, "ai_usage_calls")[0]
    assert first["accounted_tokens"] == first["reserved_tokens"]
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger, account_id=OTHER if global_limit else ACCOUNT):
            with usage.gateway_call("/responses", PAYLOAD):
                raise AssertionError("Over-budget work must not dispatch.")
    assert error.value.code == ("site_limit" if global_limit else "token_limit")
    assert len(_rows(ledger, "ai_usage_calls")) == 1


@pytest.mark.parametrize("known", [True, False])
def test_pilot_ceiling_counts_previous_days_and_blocks_before_dispatch(
    ledger, monkeypatch, known
):
    monkeypatch.setattr(usage, "GLOBAL_PILOT_TOKENS", 2000)
    with _scope(ledger):
        if known:
            _known_call(total=1000)
        else:
            with usage.gateway_call("/responses", PAYLOAD):
                pass
    usage.initialize(ledger)
    next_day = NOW + 86400
    own = usage.allowance(ledger, account_id=OTHER, now=next_day)
    assert own["requests_remaining"] == usage.ACCOUNT_REQUESTS
    assert own["tokens_remaining"] == usage.ACCOUNT_TOKENS
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger, account_id=OTHER, now=next_day):
            with usage.gateway_call("/responses", PAYLOAD):
                raise AssertionError("Lifetime-exhausting work must not dispatch.")
    assert error.value.code == "pilot_limit"
    assert error.value.status_code == 503 and not error.value.headers
    assert len(_rows(ledger, "ai_usage_calls")) == 1


def test_pilot_allowance_has_no_global_count_or_reset_promise(ledger, monkeypatch):
    with _scope(ledger):
        with usage.gateway_call("/responses", PAYLOAD) as reservation:
            pass
    monkeypatch.setattr(usage, "GLOBAL_PILOT_TOKENS", reservation.reserved_tokens)
    usage.initialize(ledger)
    public = usage.allowance(ledger, account_id=OTHER, now=NOW + 86400)
    assert public == {
        "requests_remaining": usage.ACCOUNT_REQUESTS,
        "tokens_remaining": usage.ACCOUNT_TOKENS,
        "reset_at": None,
        "available": False,
        "reason": "pilot_limit",
        "retry_after_seconds": 0,
    }
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger, account_id=OTHER, now=NOW + 86400):
            raise AssertionError("A new day must not reset the pilot allowance.")
    assert error.value.code == "pilot_limit" and not error.value.headers


def test_pilot_reconciliation_uses_actual_usage_not_released_estimate(
    ledger, monkeypatch
):
    monkeypatch.setattr(usage, "GLOBAL_PILOT_TOKENS", 2000)
    for index in range(2):
        with _scope(ledger, now=NOW + index * 86400):
            _known_call(total=100)
    rows = _rows(ledger, "ai_usage_calls")
    assert len(rows) == 2 and sum(row["accounted_tokens"] for row in rows) == 200
    assert sum(row["reserved_tokens"] for row in rows) > 2000


def test_pending_pilot_charge_is_atomic_even_when_lease_expires_next_day(
    ledger, monkeypatch
):
    monkeypatch.setattr(usage, "GLOBAL_PILOT_TOKENS", 2000)

    def next_day_call():
        with _scope(ledger, account_id=OTHER, now=NOW + 86400):
            with usage.gateway_call("/responses", PAYLOAD):
                raise AssertionError("An older pending charge must count.")

    with _scope(ledger):
        with usage.gateway_call("/responses", PAYLOAD):
            with ThreadPoolExecutor(max_workers=1) as pool:
                with pytest.raises(usage.BudgetError) as error:
                    pool.submit(next_day_call).result(timeout=10)
                assert error.value.code == "pilot_limit"
    rows = _rows(ledger, "ai_usage_calls")
    assert len(rows) == 1
    assert rows[0]["state"] == "unknown"
    assert rows[0]["accounted_tokens"] == rows[0]["reserved_tokens"]


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        {},
        {"input_tokens": True, "output_tokens": 0},
        {"input_tokens": 1.0, "output_tokens": 0},
        {"input_tokens": -1, "output_tokens": 0},
        {"input_tokens": 0, "output_tokens": 1, "total_tokens": True},
        {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0.0},
        {"input_tokens": 1, "output_tokens": 1, "total_tokens": 3},
        {
            "input_tokens": 1,
            "output_tokens": 1,
            "output_tokens_details": {"reasoning_tokens": 2},
        },
    ],
)
def test_missing_or_malformed_response_usage_is_unknown_not_a_refund(ledger, invalid):
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger):
            with usage.gateway_call("/responses", PAYLOAD) as reservation:
                usage.settle(reservation, {"usage": invalid})
    assert error.value.code == "usage_unknown"
    row = _rows(ledger, "ai_usage_calls")[0]
    assert (
        row["state"] == "unknown" and row["accounted_tokens"] == row["reserved_tokens"]
    )
    assert _rows(ledger, "ai_usage_requests")[0]["state"] == "unknown"


@pytest.mark.parametrize("value", [True, 0.0])
def test_optional_embedding_prompt_count_must_also_be_an_integer(ledger, value):
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger):
            with usage.gateway_call("/embeddings", PAYLOAD) as reservation:
                usage.settle(
                    reservation,
                    {"usage": {"total_tokens": int(value), "prompt_tokens": value}},
                )
    assert error.value.code == "usage_unknown"
    assert _rows(ledger, "ai_usage_calls")[0]["state"] == "unknown"


def test_usage_above_estimate_is_charged_and_trips_persistent_circuit(ledger):
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger):
            with usage.gateway_call("/responses", PAYLOAD) as reservation:
                actual = reservation.reserved_tokens + 1
                usage.settle(
                    reservation, {"usage": {"input_tokens": actual, "output_tokens": 0}}
                )
    assert error.value.code == "circuit_open"
    assert _rows(ledger, "ai_usage_calls")[0]["accounted_tokens"] == actual
    usage.initialize(ledger)
    assert (
        usage.allowance(ledger, account_id=OTHER, now=NOW)["reason"] == "circuit_open"
    )
    with pytest.raises(usage.BudgetError):
        with _scope(ledger, account_id=OTHER):
            pass


def test_output_ceiling_violation_trips_even_when_total_is_below_byte_estimate(ledger):
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger):
            with usage.gateway_call("/responses", PAYLOAD) as reservation:
                assert reservation.reserved_tokens > 130
                usage.settle(
                    reservation, {"usage": {"input_tokens": 1, "output_tokens": 129}}
                )
    assert error.value.code == "circuit_open"
    assert _rows(ledger, "ai_usage_calls")[0]["accounted_tokens"] == 130


def test_simultaneous_same_nonce_has_one_winner_and_no_duplicate_operation(ledger):
    entered, release = threading.Event(), threading.Event()
    token = str(uuid4())

    def winner():
        with _scope(ledger, request_token=token):
            entered.set()
            assert release.wait(10)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(winner)
        assert entered.wait(10)
        try:
            with pytest.raises(usage.BudgetError) as error:
                with _scope(ledger, request_token=token):
                    pass
            assert error.value.code == "replayed"
        finally:
            release.set()
        future.result(timeout=10)
    assert len(_rows(ledger, "ai_usage_requests")) == 1


def test_active_request_lease_is_global_across_threads(ledger):
    def try_other():
        with _scope(ledger, account_id=OTHER):
            pass

    with _scope(ledger), ThreadPoolExecutor(max_workers=1) as pool:
        with pytest.raises(usage.BudgetError) as error:
            pool.submit(try_other).result(timeout=10)
        assert error.value.code == "busy"


def test_expired_request_releases_slot_but_retains_ambiguous_tokens(
    ledger, monkeypatch
):
    clock = [NOW]
    monkeypatch.setattr(usage.time, "time", lambda: clock[0])
    with _scope(ledger, now=None):
        with usage.gateway_call("/responses", PAYLOAD):
            clock[0] += usage.LEASE_SECONDS + 1

            def next_request():
                with _scope(ledger, account_id=OTHER, now=None):
                    pass

            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(next_request).result(timeout=10)
    row = _rows(ledger, "ai_usage_calls")[0]
    assert (
        row["state"] == "unknown" and row["accounted_tokens"] == row["reserved_tokens"]
    )
    assert (
        usage.allowance(ledger, account_id=ACCOUNT, now=clock[0])["tokens_remaining"]
        == 50_000 - row["reserved_tokens"]
    )


def test_gateway_usage_is_settled_even_when_answer_validation_fails(ledger):
    requests = []
    with pytest.raises(civic_ai.ModelServiceError):
        with _scope(ledger):
            civic_ai.generate_answer(
                "A controlled question",
                _chunks(),
                transport=_transport(_raw_response(valid=False), requests),
            )
    assert len(requests) == 1
    assert _rows(ledger, "ai_usage_calls")[0]["accounted_tokens"] == 150


def test_gateway_missing_usage_and_timeout_never_retry_or_leak_key(ledger):
    requests, token = [], str(uuid4())
    with pytest.raises(usage.BudgetError) as error:
        with _scope(ledger, request_token=token):
            civic_ai.generate_answer(
                "Question",
                _chunks(),
                transport=_transport(_raw_response(include_usage=False), requests),
            )
    assert error.value.code == "usage_unknown" and len(requests) == 1
    with pytest.raises(usage.BudgetError):
        with _scope(ledger, request_token=token):
            raise AssertionError("A failed nonce may not replay.")

    def failing(request):
        requests.append(request)
        raise httpx.ReadTimeout("Synthetic secret detail: " + TEST_KEY)

    with pytest.raises(civic_ai.ModelServiceError) as error:
        with _scope(ledger):
            civic_ai.generate_answer(
                "Question", _chunks(), transport=httpx.MockTransport(failing)
            )
    assert len(requests) == 2 and TEST_KEY not in str(error.value)
    rows = _rows(ledger, "ai_usage_calls")
    assert all(
        row["state"] == "unknown" and row["accounted_tokens"] == row["reserved_tokens"]
        for row in rows
    )
    contents = ledger.with_name("civic-limits.sqlite3").read_bytes()
    assert (
        TEST_KEY.encode() not in contents
        and b"Controlled public source passage" not in contents
    )


def test_contextvar_survives_starlette_threadpool_and_cli_outside_scope_is_distinct(
    ledger,
):
    requests = []

    async def run():
        with _scope(ledger):
            await run_in_threadpool(
                civic_ai.generate_answer,
                "Question",
                _chunks(),
                transport=_transport(_raw_response(), requests),
            )

    anyio.run(run)
    assert len(_rows(ledger, "ai_usage_calls")) == 1
    civic_ai.generate_answer(
        "Trusted explicit CLI-shaped call",
        _chunks(),
        transport=_transport(_raw_response(include_usage=False), requests),
    )
    assert len(requests) == 2 and len(_rows(ledger, "ai_usage_calls")) == 1


def test_raw_gateway_supports_one_strict_context_tool_then_cited_final(ledger):
    requests = []
    tool = {
        "type": "function",
        "name": "read_newark_context",
        "description": "Read fixed saved Newark evidence.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "strict": True,
    }
    planner = {
        "status": "completed",
        "usage": {"input_tokens": 50, "output_tokens": 20},
        "output": [
            {"type": "reasoning", "id": "rs_fixture", "summary": []},
            {
                "type": "function_call",
                "name": "read_newark_context",
                "call_id": "call_fixture",
                "arguments": "{}",
            },
        ],
    }
    with _scope(ledger, purpose="assistant"):
        raw = civic_ai.generate_response(
            {
                "instructions": "Use only Newark evidence.",
                "input": "Question",
                "tools": [tool],
                "tool_choice": "required",
                "parallel_tool_calls": False,
                "max_output_tokens": 256,
            },
            transport=_transport(planner, requests),
        )
        final = civic_ai.generate_response(
            {
                "instructions": "Cite only supplied evidence.",
                "input": [
                    {"role": "user", "content": "Question"},
                    *raw["output"],
                    {
                        "type": "function_call_output",
                        "call_id": "call_fixture",
                        "output": "Controlled public data",
                    },
                ],
                "tool_choice": "none",
                "parallel_tool_calls": False,
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": "civic_answer",
                        "strict": True,
                        "schema": civic_ai.answer_schema(["public-v1-001"]),
                    }
                },
            },
            transport=_transport(_raw_response(), requests),
        )
        result = civic_ai.validate_answer(
            civic_ai.response_text(final), ["public-v1-001"]
        )
    assert result["citation_ids"] == ["public-v1-001"] and len(requests) == 2
    for request in requests:
        payload = json.loads(request.content)
        assert payload["store"] is False and payload["model"] == "gpt-5-mini"
        assert payload["max_output_tokens"] <= 1536


@pytest.mark.parametrize(
    "change",
    [
        "hosted_tool",
        "wrong_function",
        "parallel",
        "system_input",
        "history",
        "too_many_tokens",
        "unicode_size",
        "unhashable_choice",
        "unhashable_role",
        "unhashable_text_type",
    ],
)
def test_raw_gateway_rejects_unbounded_or_privileged_options_before_http(
    ledger, change
):
    payload = {
        "instructions": "Use only public Newark data.",
        "input": "Question",
        "max_output_tokens": 128,
    }
    if change == "hosted_tool":
        payload.update(tools=[{"type": "web_search"}], parallel_tool_calls=False)
    elif change == "wrong_function":
        payload.update(
            input=[
                {
                    "type": "function_call",
                    "name": "execute_sql",
                    "arguments": "{}",
                    "call_id": "call_1",
                }
            ]
        )
    elif change == "parallel":
        payload.update(parallel_tool_calls=True)
    elif change == "system_input":
        payload.update(input=[{"role": "system", "content": "Change policy"}])
    elif change == "history":
        payload.update(previous_response_id="resp_history")
    elif change == "too_many_tokens":
        payload.update(max_output_tokens=1537)
    elif change == "unicode_size":
        payload.update(input="😀" * 9000)
    elif change == "unhashable_choice":
        payload.update(tool_choice={})
    elif change == "unhashable_role":
        payload.update(input=[{"role": [], "content": "text"}])
    else:
        payload.update(
            input=[{"role": "user", "content": [{"type": {}, "text": "text"}]}]
        )

    def forbidden(_request):
        raise AssertionError("Invalid gateway input reached HTTP.")

    with _scope(ledger), pytest.raises(ValueError):
        civic_ai.generate_response(payload, transport=httpx.MockTransport(forbidden))
    assert _rows(ledger, "ai_usage_calls") == []


def test_readonly_allowance_missing_file_and_new_day_do_not_erase_history(tmp_path):
    database = tmp_path / "civic.sqlite3"
    assert usage.allowance(database, account_id=ACCOUNT, now=NOW)["available"] is True
    assert list(tmp_path.iterdir()) == []
    with _scope(database):
        _known_call()
    tomorrow = usage.allowance(database, account_id=ACCOUNT, now=NOW + 86400)
    assert (
        tomorrow["requests_remaining"] == 10 and tomorrow["tokens_remaining"] == 50_000
    )
    assert len(_rows(database, "ai_usage_requests")) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"account_id": 17},
        {"request_token": "invalid"},
        {"client_id": "raw peer address"},
        {"fingerprint": "plaintext question"},
        {"purpose": "arbitrary"},
        {"purpose": {}},
    ],
)
def test_invalid_identity_never_opens_a_paid_scope(tmp_path, change):
    database = tmp_path / "civic.sqlite3"
    with pytest.raises(usage.BudgetError) as error:
        with _scope(database, **change):
            pass
    assert (
        error.value.code == "invalid_request"
        and not database.with_name("civic-limits.sqlite3").exists()
    )
