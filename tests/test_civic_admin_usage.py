"""Offline checks for role-based AI allowance and shared cost accounting."""

from uuid import uuid4

import pytest

from app import civic_usage as usage

PEER = "a" * 64
NOW = 1_800_000_000


def scope(database, account, *, is_admin=False, token=None):
    return usage.request_scope(
        database,
        account_id=account,
        client_id=PEER,
        request_token=token or uuid4(),
        purpose="chat",
        fingerprint="b" * 64,
        now=NOW,
        is_admin=is_admin,
    )


def allowance(database, account, *, is_admin=False):
    return usage.allowance(
        database, account_id=str(account), client_id=PEER, now=NOW, is_admin=is_admin
    )


def embedding():
    return usage.gateway_call("/embeddings", {"input": "Newark"})


def test_admin_operations_skip_counts_and_keep_member_slots(tmp_path, monkeypatch):
    database = tmp_path / "civic.sqlite3"
    admin, member = uuid4(), uuid4()
    for cap in ("CLIENT_REQUESTS", "ACCOUNT_REQUESTS", "GLOBAL_REQUESTS"):
        monkeypatch.setattr(usage, cap, 1)

    for _ in range(2):
        with scope(database, admin, is_admin=True):
            pass
    # The same identity as a member still has its ordinary slot after admin use.
    assert allowance(database, admin)["requests_remaining"] == 1
    with scope(database, member):
        pass
    assert allowance(database, member)["reason"] == "client_limit"
    # The member and admin share a peer and the site's ordinary count is full.
    # Pass the same account too, so all three operation limits apply at once.
    available = allowance(database, member, is_admin=True)
    assert available["available"]
    assert available["requests_remaining"] is None
    assert available["tokens_remaining"] is None
    assert available["reset_at"] is None
    with scope(database, member, is_admin=True):
        pass
    assert allowance(database, member, is_admin="true")["reason"] == "client_limit"


@pytest.mark.parametrize(
    "shared_cap,reason",
    [("GLOBAL_TOKENS", "site_limit"), ("GLOBAL_PILOT_TOKENS", "pilot_limit")],
)
def test_admin_charges_count_towards_shared_daily_and_pilot_limits(
    tmp_path, monkeypatch, shared_cap, reason
):
    database = tmp_path / "civic.sqlite3"
    admin = uuid4()
    monkeypatch.setattr(usage, "ACCOUNT_TOKENS", 1)
    with scope(database, admin, is_admin=True):
        with embedding() as call:
            usage.settle(call, {"usage": {"total_tokens": 30}})
    # The ledger debits actual usage, releasing the rest of the estimate.
    monkeypatch.setattr(usage, shared_cap, 31)
    assert allowance(database, admin, is_admin=True)["available"]
    with (
        scope(database, admin, is_admin=True),
        pytest.raises(usage.BudgetError) as failure,
    ):
        with embedding():
            pytest.fail("Oversized reservation was admitted")
    assert failure.value.code == reason
    monkeypatch.setattr(usage, shared_cap, 30)
    exhausted = allowance(database, admin, is_admin=True)
    assert exhausted["reason"] == reason
    assert bool(exhausted["reset_at"]) == (reason == "site_limit")
    assert allowance(database, uuid4())["reason"] == reason


def test_admin_keeps_nonce_lease_and_per_operation_model_call_bounds(tmp_path):
    database = tmp_path / "civic.sqlite3"
    admin, token = uuid4(), uuid4()
    with scope(database, admin, is_admin=True, token=token):
        assert allowance(database, uuid4(), is_admin=True)["reason"] == "busy"
        with embedding() as call:
            usage.settle(call, {"usage": {"total_tokens": 10}})
        with pytest.raises(usage.BudgetError) as failure, embedding():
            pytest.fail("A second embedding call was admitted")
        assert failure.value.code == "call_limit"
    for is_admin in (False, True):
        with (
            pytest.raises(usage.BudgetError) as failure,
            scope(database, admin, is_admin=is_admin, token=token),
        ):
            pytest.fail("A reused request token was admitted")
        assert failure.value.code == "replayed"
