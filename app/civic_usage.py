"""Atomic web-AI allowances in the existing private Civic limits database.

Reservations are conservative UTF-8 payload bytes plus framing overhead and the
output ceiling, not tokenizer counts or an OpenAI billing cap. Questions,
answers, prompts and API keys are never saved here. Explicit trusted CLI calls
outside request_scope remain outside this web ledger.
"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.private_files import private_directory, private_file

CLIENT_REQUESTS = 5
ACCOUNT_REQUESTS = 10
GLOBAL_REQUESTS = 30
ACCOUNT_TOKENS = 50_000
GLOBAL_TOKENS = 200_000
GLOBAL_PILOT_TOKENS = 1_000_000
# Ordinary five-minute request buckets start at zero. Admin operations have no
# request-count bucket, but retain their actual account, client, time and charges.
NO_REQUEST_WINDOW = -1
LEASE_SECONDS = 180
MAX_CALLS = 3
MAX_RESPONSES = 2
MAX_EMBEDDINGS = 1
INPUT_OVERHEAD = 1024
PURPOSES = {"chat", "briefing", "assistant", "summary"}
_CURRENT = ContextVar("civic_ai_request", default=None)
_ERRORS = {
    "invalid_request": (422, "Refresh the form before requesting AI assistance."),
    "replayed": (
        409,
        "This AI request was already processed or started. No new call was made.",
    ),
    "conflict": (409, "This request token was already used for different input."),
    "expired": (409, "This AI request expired. No automatic retry was made."),
    "client_limit": (429, "Too many AI requests. Wait before trying again."),
    "request_limit": (
        429,
        "Your daily AI request allowance is used.",
    ),
    "token_limit": (
        429,
        "Your daily AI token allowance cannot cover this request.",
    ),
    "site_limit": (
        429,
        "The site has reached its daily AI allowance.",
    ),
    "pilot_limit": (
        503,
        "AI assistance is unavailable pending an operator budget review.",
    ),
    "busy": (429, "Another AI request is being prepared. Try again shortly."),
    "call_limit": (
        429,
        "This request reached its AI call limit. No additional call was made.",
    ),
    "usage_unknown": (
        503,
        "AI usage could not be verified. Its reservation was kept; no retry was made.",
    ),
    "circuit_open": (
        503,
        "AI assistance is unavailable pending an operator check.",
    ),
    "unavailable": (
        503,
        "AI allowance storage is unavailable. No additional call was made.",
    ),
}


class BudgetError(HTTPException):
    """An allowlisted explanation and retry hint, never a query or provider body."""

    def __init__(self, code="unavailable", *, retry_after=0):
        self.code = code if code in _ERRORS else "unavailable"
        status, detail = _ERRORS[self.code]
        headers = (
            {"Retry-After": str(max(1, math.ceil(retry_after)))}
            if retry_after
            else None
        )
        super().__init__(status, detail, headers=headers)


@dataclass(frozen=True)
class RequestScope:
    """Only server-created account identity and opaque request identifiers."""

    path: Path
    request_id: str
    account_id: str
    fixed_now: float | None
    is_admin: bool


@dataclass(frozen=True)
class CallReservation:
    """A single, already-accounted outbound call within one web operation."""

    scope: RequestScope
    call_id: str
    reserved_tokens: int
    output_limit: int


def _timestamp(value=None):
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise BudgetError("invalid_request")
        value = value.timestamp()
    value = time.time() if value is None else value
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise BudgetError("invalid_request")
    return float(value)


def _path(database):
    return Path(database).with_name("civic-limits.sqlite3")


@contextmanager
def _connection(path):
    if path.is_symlink() or not path.is_file():
        raise BudgetError()
    try:
        with closing(sqlite3.connect(path, timeout=5)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                yield connection
    except (OSError, sqlite3.Error, OverflowError):
        raise BudgetError() from None


def _prepare_file(path):
    """Create or tighten the existing private ledger before opening SQLite."""
    private_directory(path.parent)
    if path.is_symlink():
        raise BudgetError()
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(descriptor)
    private_file(path)


def initialize(database):
    """Extend the existing private limits file; preserve legacy request counters."""
    path = _path(database)
    try:
        _prepare_file(path)
        with _connection(path) as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS ai_usage_requests (
                    id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
                    client_id TEXT NOT NULL, request_token TEXT NOT NULL,
                    purpose TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    day INTEGER NOT NULL, client_window INTEGER NOT NULL,
                    started_at REAL NOT NULL, lease_until REAL NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('active','completed','failed','unknown')),
                    UNIQUE(account_id,request_token)
                );
                CREATE INDEX IF NOT EXISTS ai_usage_account ON ai_usage_requests(account_id,day);
                CREATE INDEX IF NOT EXISTS ai_usage_client ON ai_usage_requests(client_id,client_window);
                CREATE TABLE IF NOT EXISTS ai_usage_calls (
                    id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES ai_usage_requests(id),
                    kind TEXT NOT NULL, reserved_tokens INTEGER NOT NULL,
                    accounted_tokens INTEGER NOT NULL, input_tokens INTEGER, output_tokens INTEGER,
                    state TEXT NOT NULL CHECK(state IN ('reserved','settled','unknown'))
                );
                CREATE INDEX IF NOT EXISTS ai_usage_call_request ON ai_usage_calls(request_id);
                CREATE TABLE IF NOT EXISTS ai_usage_control (
                    id INTEGER PRIMARY KEY CHECK(id=1), tripped INTEGER NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO ai_usage_control VALUES(1,0);
                """)
    except (OSError, ValueError):
        raise BudgetError() from None


def _tokens(connection, day, account_id=None):
    query = (
        "SELECT COALESCE(SUM(c.accounted_tokens),0) FROM ai_usage_calls c "
        "JOIN ai_usage_requests r ON r.id=c.request_id WHERE r.day=?"
    )
    arguments = [day]
    if account_id is not None:
        query += " AND r.account_id=?"
        arguments.append(account_id)
    return connection.execute(query, arguments).fetchone()[0]


def _pilot_tokens(connection):
    """Known charges and all pending/unknown reservations survive daily resets."""
    return connection.execute(
        "SELECT COALESCE(SUM(accounted_tokens),0) FROM ai_usage_calls"
    ).fetchone()[0]


def _remaining(connection, account_id, timestamp, client_id=None):
    day = int(timestamp // 86400)
    account = connection.execute(
        "SELECT COUNT(*) FROM ai_usage_requests WHERE day=? AND account_id=? "
        "AND client_window!=?",
        (day, account_id, NO_REQUEST_WINDOW),
    ).fetchone()[0]
    global_count = connection.execute(
        "SELECT COUNT(*) FROM ai_usage_requests WHERE day=? AND client_window!=?",
        (day, NO_REQUEST_WINDOW),
    ).fetchone()[0]
    client = (
        connection.execute(
            "SELECT COUNT(*) FROM ai_usage_requests "
            "WHERE client_window=? AND client_id=?",
            (int(timestamp // 300), client_id),
        ).fetchone()[0]
        if client_id
        else 0
    )
    return {
        "requests_remaining": max(0, ACCOUNT_REQUESTS - account),
        "tokens_remaining": max(
            0, ACCOUNT_TOKENS - _tokens(connection, day, account_id)
        ),
        "site_requests": max(0, GLOBAL_REQUESTS - global_count),
        "site_tokens": max(0, GLOBAL_TOKENS - _tokens(connection, day)),
        "pilot_tokens": max(0, GLOBAL_PILOT_TOKENS - _pilot_tokens(connection)),
        "client_requests": max(0, CLIENT_REQUESTS - client),
        "busy": connection.execute(
            "SELECT 1 FROM ai_usage_requests "
            "WHERE state='active' AND lease_until>? LIMIT 1",
            (timestamp,),
        ).fetchone()
        is not None,
        "tripped": bool(
            connection.execute(
                "SELECT tripped FROM ai_usage_control WHERE id=1"
            ).fetchone()[0]
        ),
    }


def _reason(remaining, is_admin):
    if remaining["tripped"] or not remaining["pilot_tokens"]:
        return "circuit_open" if remaining["tripped"] else "pilot_limit"
    if not is_admin:
        if not remaining["client_requests"]:
            return "client_limit"
        if not remaining["requests_remaining"]:
            return "request_limit"
        if not remaining["tokens_remaining"]:
            return "token_limit"
    if not remaining["site_tokens"] or (
        not is_admin and not remaining["site_requests"]
    ):
        return "site_limit"
    return "busy" if remaining["busy"] else None


def _retry_after_seconds(reason, timestamp):
    if not reason or reason in {"circuit_open", "unavailable", "pilot_limit"}:
        return 0
    if reason == "busy":
        return 10
    window = 300 if reason == "client_limit" else 86400
    return math.ceil((int(timestamp // window) + 1) * window - timestamp)


def allowance(database, *, account_id, client_id=None, now=None, is_admin=False):
    """Use the route's verified role for personal caps and shared availability."""
    is_admin = is_admin is True
    timestamp = _timestamp(now)
    reset = (int(timestamp // 86400) + 1) * 86400
    remaining = {
        "requests_remaining": ACCOUNT_REQUESTS,
        "tokens_remaining": ACCOUNT_TOKENS,
        "site_requests": GLOBAL_REQUESTS,
        "site_tokens": GLOBAL_TOKENS,
        "pilot_tokens": GLOBAL_PILOT_TOKENS,
        "client_requests": CLIENT_REQUESTS,
        "busy": False,
        "tripped": False,
    }
    try:
        if _path(database).exists():
            with _connection(_path(database)) as connection:
                if connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='ai_usage_requests'"
                ).fetchone():
                    remaining = _remaining(connection, account_id, timestamp, client_id)
        reason = _reason(remaining, is_admin)
    except BudgetError:
        reason = "unavailable"
    return {
        "requests_remaining": None if is_admin else remaining["requests_remaining"],
        "tokens_remaining": None if is_admin else remaining["tokens_remaining"],
        "reset_at": (
            None
            if reason == "pilot_limit" or (is_admin and reason != "site_limit")
            else datetime.fromtimestamp(reset, timezone.utc).isoformat()
        ),
        "available": reason is None,
        "reason": reason,
        "retry_after_seconds": _retry_after_seconds(reason, timestamp),
    }


def _begin(database, identity, now, is_admin):
    account_id, client_id, request_token, purpose, fingerprint = (
        identity[key]
        for key in (
            "account_id",
            "client_id",
            "request_token",
            "purpose",
            "fingerprint",
        )
    )
    try:
        account_id, request_token = str(UUID(str(account_id))), str(
            UUID(str(request_token))
        )
    except (ValueError, TypeError, AttributeError):
        raise BudgetError("invalid_request") from None
    if not isinstance(purpose, str) or purpose not in PURPOSES:
        raise BudgetError("invalid_request")
    if (
        not isinstance(client_id, str)
        or not re.fullmatch(r"[a-f0-9]{64}", client_id)
        or not isinstance(fingerprint, str)
        or not re.fullmatch(r"[a-f0-9]{64}", fingerprint)
    ):
        raise BudgetError("invalid_request")
    timestamp = _timestamp(now)
    initialize(database)
    path, identifier = _path(database), str(uuid4())
    with _connection(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute(
            "SELECT purpose,fingerprint FROM ai_usage_requests "
            "WHERE account_id=? AND request_token=?",
            (account_id, request_token),
        ).fetchone()
        if previous:
            raise BudgetError(
                "replayed"
                if previous["purpose"] == purpose
                and previous["fingerprint"] == fingerprint
                else "conflict"
            )
        connection.execute(
            "UPDATE ai_usage_calls SET state='unknown' WHERE state='reserved' "
            "AND request_id IN (SELECT id FROM ai_usage_requests "
            "WHERE state='active' AND lease_until<=?)",
            (timestamp,),
        )
        connection.execute(
            "UPDATE ai_usage_requests SET state='unknown' "
            "WHERE state='active' AND lease_until<=?",
            (timestamp,),
        )
        reason = _reason(
            _remaining(connection, account_id, timestamp, client_id), is_admin
        )
        if reason:
            raise BudgetError(
                reason, retry_after=_retry_after_seconds(reason, timestamp)
            )
        connection.execute(
            "INSERT INTO ai_usage_requests VALUES(?,?,?,?,?,?,?,?,?,?,'active')",
            (
                identifier,
                account_id,
                client_id,
                request_token,
                purpose,
                fingerprint,
                int(timestamp // 86400),
                NO_REQUEST_WINDOW if is_admin else int(timestamp // 300),
                timestamp,
                timestamp + LEASE_SECONDS,
            ),
        )
    return RequestScope(
        path, identifier, account_id, timestamp if now is not None else None, is_admin
    )


def _finish(scope, success):
    with _connection(scope.path) as connection:
        unknown = connection.execute(
            "SELECT 1 FROM ai_usage_calls "
            "WHERE request_id=? AND state!='settled' LIMIT 1",
            (scope.request_id,),
        ).fetchone()
        state = "unknown" if unknown else "completed" if success else "failed"
        connection.execute(
            "UPDATE ai_usage_requests SET state=? WHERE id=? AND state='active'",
            (state, scope.request_id),
        )


@contextmanager
def request_scope(database, *, is_admin=False, **identity):
    """Authenticate/CSRF at the route first; one account nonce permits one operation."""
    if _CURRENT.get() is not None:
        raise BudgetError("invalid_request")
    now = identity.pop("now", None)
    if set(identity) != {
        "account_id",
        "client_id",
        "request_token",
        "purpose",
        "fingerprint",
    }:
        raise BudgetError("invalid_request")
    scope = _begin(database, identity, now, is_admin is True)
    token = _CURRENT.set(scope)
    try:
        yield scope
    except BaseException:
        try:
            _finish(scope, False)
        except BudgetError:
            pass
        raise
    else:
        _finish(scope, True)
    finally:
        _CURRENT.reset(token)


def _reserve_call(scope, endpoint, payload):
    timestamp = _timestamp(scope.fixed_now)
    if not isinstance(endpoint, str) or not isinstance(payload, dict):
        raise BudgetError("invalid_request")
    kind = {"/responses": "response", "/embeddings": "embedding"}.get(endpoint)
    if kind is None:
        raise BudgetError("invalid_request")
    try:
        size = len(
            json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        )
    except (TypeError, ValueError, RecursionError):
        raise BudgetError("invalid_request") from None
    reserved = (
        size
        + INPUT_OVERHEAD
        + (payload.get("max_output_tokens", 0) if kind == "response" else 0)
    )
    with _connection(scope.path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        request = connection.execute(
            "SELECT * FROM ai_usage_requests WHERE id=?", (scope.request_id,)
        ).fetchone()
        if (
            request is None
            or request["state"] != "active"
            or request["lease_until"] <= timestamp
        ):
            raise BudgetError("expired")
        if connection.execute(
            "SELECT 1 FROM ai_usage_calls "
            "WHERE request_id=? AND state='reserved' LIMIT 1",
            (scope.request_id,),
        ).fetchone():
            raise BudgetError("busy", retry_after=10)
        counts = connection.execute(
            "SELECT COUNT(*) total, COALESCE(SUM(kind=?),0) same_kind "
            "FROM ai_usage_calls WHERE request_id=?",
            (kind, scope.request_id),
        ).fetchone()
        if counts["total"] >= MAX_CALLS or counts["same_kind"] >= (
            MAX_RESPONSES if kind == "response" else MAX_EMBEDDINGS
        ):
            raise BudgetError("call_limit")
        if connection.execute(
            "SELECT tripped FROM ai_usage_control WHERE id=1"
        ).fetchone()[0]:
            raise BudgetError("circuit_open")
        if _pilot_tokens(connection) + reserved > GLOBAL_PILOT_TOKENS:
            raise BudgetError("pilot_limit")
        if (
            not scope.is_admin
            and _tokens(connection, request["day"], scope.account_id) + reserved
            > ACCOUNT_TOKENS
        ):
            raise BudgetError(
                "token_limit", retry_after=(request["day"] + 1) * 86400 - timestamp
            )
        if _tokens(connection, request["day"]) + reserved > GLOBAL_TOKENS:
            raise BudgetError(
                "site_limit", retry_after=(request["day"] + 1) * 86400 - timestamp
            )
        identifier = str(uuid4())
        connection.execute(
            "INSERT INTO ai_usage_calls VALUES(?,?,?,?,?,NULL,NULL,'reserved')",
            (identifier, scope.request_id, kind, reserved, reserved),
        )
        connection.execute(
            "UPDATE ai_usage_requests SET lease_until=? WHERE id=?",
            (timestamp + LEASE_SECONDS, scope.request_id),
        )
    return CallReservation(
        scope,
        identifier,
        reserved,
        payload.get("max_output_tokens", 0) if kind == "response" else 0,
    )


@contextmanager
def gateway_call(endpoint, payload):
    """No context is the explicit trusted-CLI boundary; web routes always scope."""
    scope = _CURRENT.get()
    if scope is None:
        yield None
        return
    reservation = _reserve_call(scope, endpoint, payload)
    try:
        yield reservation
    finally:
        with _connection(scope.path) as connection:
            connection.execute(
                "UPDATE ai_usage_calls SET state='unknown' "
                "WHERE id=? AND state='reserved'",
                (reservation.call_id,),
            )


def settle(reservation, response):
    """Reconcile before answer validation; reasoning is already in output_tokens."""
    usage = response.get("usage") if isinstance(response, dict) else None
    if not isinstance(usage, dict):
        raise BudgetError("usage_unknown")
    with _connection(reservation.scope.path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        call = connection.execute(
            "SELECT * FROM ai_usage_calls WHERE id=?", (reservation.call_id,)
        ).fetchone()
        if call is None or call["state"] == "settled":
            raise BudgetError("conflict")
        fields = (
            ("input_tokens", "output_tokens")
            if call["kind"] == "response"
            else ("total_tokens",)
        )
        values = [usage.get(field) for field in fields]
        if any(
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 0 <= value <= 1_000_000_000
            for value in values
        ):
            raise BudgetError("usage_unknown")
        total = sum(values)
        field = "total_tokens" if call["kind"] == "response" else "prompt_tokens"
        if field in usage and (
            isinstance(usage[field], bool)
            or not isinstance(usage[field], int)
            or usage[field] != total
        ):
            raise BudgetError("usage_unknown")
        if call["kind"] == "response":
            _usage_details(usage, values)
        connection.execute(
            "UPDATE ai_usage_calls SET state='settled', accounted_tokens=?, "
            "input_tokens=?, output_tokens=? WHERE id=?",
            (
                total,
                values[0],
                values[1] if len(values) > 1 else 0,
                reservation.call_id,
            ),
        )
        exceeded = total > call["reserved_tokens"] or (
            call["kind"] == "response"
            and (
                values[1] > reservation.output_limit
                or values[0] > reservation.reserved_tokens - reservation.output_limit
            )
        )
        if exceeded:
            connection.execute("UPDATE ai_usage_control SET tripped=1 WHERE id=1")
    if exceeded:
        raise BudgetError("circuit_open")


def _usage_details(usage, values):
    for detail, field, ceiling in (
        ("input_tokens_details", "cached_tokens", values[0]),
        ("output_tokens_details", "reasoning_tokens", values[1]),
    ):
        if detail in usage and (
            not isinstance(usage[detail], dict)
            or isinstance(usage[detail].get(field), bool)
            or not isinstance(usage[detail].get(field), int)
            or not 0 <= usage[detail][field] <= ceiling
        ):
            raise BudgetError("usage_unknown")
