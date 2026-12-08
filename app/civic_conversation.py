"""Browser-private, expiring Ask Newark history. Only the server records answers."""

from contextlib import closing, contextmanager
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time

from app import civic_assistant, security
from app.private_files import private_file

DAYS = 7
TTL = DAYS * 24 * 60 * 60
MAX_TURNS = 12
MAX_THREADS = 1000
MAX_HISTORY_BYTES = 180_000
EMPTY = {
    "turns": [],
    "draft": "",
    "mode": "search",
    "meeting": None,
    "retry_token": None,
}
_COOKIE = re.compile(r"[0-9a-f]{64}")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, expires INTEGER NOT NULL,
    turns TEXT NOT NULL DEFAULT '[]', draft TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'search', meeting TEXT NOT NULL DEFAULT 'null',
    retry_token TEXT
);
CREATE INDEX IF NOT EXISTS conversations_expiry ON conversations(expires);
"""


def prune(database_file):
    """The existing scheduled worker removes expired conversations on disk."""
    path = database_file.with_name("civic-conversations.sqlite3")
    if not path.is_file() or path.is_symlink():
        return
    try:
        with closing(sqlite3.connect(path, timeout=0.5)) as connection:
            with connection:
                connection.execute(
                    "DELETE FROM conversations WHERE expires<=?", (int(time.time()),)
                )
    except sqlite3.Error:
        # A busy store or a first-time schema setup can wait for the next tick.
        return


def _cookie_name(request):
    return (
        "__Host-newark-chat"
        if request.app.state.settings.cookie_secure
        else "newark-chat"
    )


def _path(request):
    return request.app.state.settings.database.with_name("civic-conversations.sqlite3")


def _connect(request):
    path = _path(request)
    if path.is_symlink():
        raise ValueError("Invalid private conversation store.")
    if not path.exists():
        try:
            path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            if path.is_symlink() or not path.is_file():
                raise ValueError("Invalid private conversation store.") from None
        else:
            private_file(path)
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.executescript(_SCHEMA)
    return connection


@contextmanager
def _transaction(request):
    with closing(_connect(request)) as connection:
        with connection:
            yield connection


def _owner(request):
    user = security.authenticate(request)
    return user["id"] if user else ""


def _cookie(request):
    value = request.cookies.get(_cookie_name(request), "")
    return value if _COOKIE.fullmatch(value) else None


def _key(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _row(connection, key, owner):
    return connection.execute(
        "SELECT * FROM conversations WHERE id = ? AND owner = ? AND expires > ?",
        (key, owner, int(time.time())),
    ).fetchone()


def owner_marker(request):
    """Bind composer writes from an open page to its current login state."""
    return hmac.new(
        request.app.state.settings.secret.encode(),
        ("civic-chat-owner:" + _owner(request)).encode(),
        hashlib.sha256,
    ).hexdigest()


def state(request):
    """Read the requesting browser's own history only. Visiting creates no rows."""
    value = _cookie(request)
    if not value or not _path(request).is_file():
        return {**EMPTY, "owner": owner_marker(request)}
    try:
        with closing(_connect(request)) as connection:
            row = _row(connection, _key(value), _owner(request))
    except (OSError, ValueError, sqlite3.Error):
        return {**EMPTY, "owner": owner_marker(request)}
    if not row:
        return {**EMPTY, "owner": owner_marker(request)}
    return {
        "owner": owner_marker(request),
        "turns": json.loads(row["turns"]),
        "draft": row["draft"],
        "mode": row["mode"],
        "meeting": json.loads(row["meeting"]),
        "retry_token": row["retry_token"],
    }


def previous(request, turn_id=None):
    """Only look up an answer in this cookie and account's unexpired conversation."""
    return next(
        (
            turn
            for turn in reversed(state(request)["turns"])
            if turn_id is None or turn["id"] == turn_id
        ),
        None,
    )


def begin(request):
    """Find or create the current thread after a CSRF-protected mutation."""
    owner = _owner(request)
    value = _cookie(request)
    now = int(time.time())
    with _transaction(request) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM conversations WHERE expires <= ?", (now,))
        if value and _row(connection, _key(value), owner):
            return value, owner
        value = secrets.token_hex(32)
        if (
            connection.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            >= MAX_THREADS
        ):
            raise ValueError("Conversation storage is temporarily full.")
        connection.execute(
            "INSERT INTO conversations (id,owner,expires) VALUES (?,?,?)",
            (_key(value), owner, now + TTL),
        )
    return value, owner


def start_turn(request):
    """A temporary storage failure must leave the answer endpoint usable."""
    try:
        return begin(request)
    except (OSError, ValueError, sqlite3.Error):
        return None


def mark_cookie(request, response, identity):
    """The browser receives only an opaque key scoped to this host."""
    response.set_cookie(
        _cookie_name(request),
        identity[0],
        max_age=TTL,
        httponly=True,
        secure=request.app.state.settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def record(request, identity, question, result):
    """Append in one transaction, capping history bytes and complete exchanges."""
    value, owner = identity
    public = {
        key: result[key]
        for key in (
            "answer",
            "answer_details",
            "model",
            "insufficient_evidence",
            "checked_at",
            "sources",
            "citation_ids",
            "meeting_context",
            "mode",
            "reason",
            "retrieval",
        )
        if key in result
    }
    turn_id = secrets.token_hex(16)
    turn = {
        "id": turn_id,
        "mode": question.mode,
        "question": (
            "Private question omitted"
            if civic_assistant.private_prompt(question.question)
            else question.question
        ),
        "result": public,
    }
    with _transaction(request) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _row(connection, _key(value), owner)
        if not row:
            return None
        turns = (json.loads(row["turns"]) + [turn])[-MAX_TURNS:]
        encoded = json.dumps(turns, separators=(",", ":"))
        while len(encoded.encode()) > MAX_HISTORY_BYTES and len(turns) > 1:
            turns.pop(0)
            encoded = json.dumps(turns, separators=(",", ":"))
        if len(encoded.encode()) > MAX_HISTORY_BYTES:
            return None
        connection.execute(
            "UPDATE conversations SET turns=?, expires=?, "
            "draft=CASE WHEN trim(draft)=? THEN '' ELSE draft END, "
            "meeting=?,mode=?,retry_token=NULL WHERE id=? AND owner=?",
            (
                encoded,
                int(time.time()) + TTL,
                question.question,
                json.dumps(public.get("meeting_context")),
                question.mode,
                _key(value),
                owner,
            ),
        )
    return turn_id


def finish_turn(request, identity, question, result):
    """Preserve the completed answer even if the private history store is full."""
    if not identity:
        return None
    try:
        return record(request, identity, question, result)
    except (OSError, ValueError, sqlite3.Error):
        return None


def draft(request, identity, values):
    """Only the editable composer fields can be supplied by a browser."""
    value, owner = identity
    with _transaction(request) as connection:
        connection.execute(
            "UPDATE conversations SET draft=?,mode=?,meeting=?,retry_token=?,expires=? "
            "WHERE id=? AND owner=?",
            (
                "" if civic_assistant.private_prompt(values.draft) else values.draft,
                values.mode,
                json.dumps(values.meeting.model_dump() if values.meeting else None),
                str(values.retry_token) if values.retry_token else None,
                int(time.time()) + TTL,
                _key(value),
                owner,
            ),
        )


def clear(request, response):
    """Erase the thread and remove its browser cookie."""
    value = _cookie(request)
    if value and _path(request).is_file():
        with _transaction(request) as connection:
            connection.execute(
                "DELETE FROM conversations WHERE id=? AND owner=?",
                (_key(value), _owner(request)),
            )
    response.delete_cookie(
        _cookie_name(request),
        path="/",
        secure=request.app.state.settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
