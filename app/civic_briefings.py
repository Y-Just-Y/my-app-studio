"""Private draft briefings with immutable public-source snapshots.

This store is separate from accounts and the public search corpus. It never
imports sources, embeds text or sends edited/private draft text to a model.
"""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from app import civic_briefing_workflow as workflow
from app import civic_refresh, civic_store, database
from app.private_files import private_directory, private_file

LIST_LIMIT = 50
MAX_SOURCES = 5


class BriefingConflict(ValueError):
    """A replay, changed source or outdated edit needs an explicit new decision."""


def _now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _connection(path, *, readonly=False):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Briefing storage is unavailable.")
    target = path.resolve().as_uri() + "?mode=ro" if readonly else str(path)
    with closing(sqlite3.connect(target, uri=readonly, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        if readonly:
            connection.execute("PRAGMA query_only = ON")
        with connection:
            yield connection


def initialize(path):
    """Prepare a private file without modifying either existing application DB."""
    path = Path(path)
    private_directory(path.parent)
    if path.is_symlink():
        raise ValueError("Briefing storage must be an ordinary private file.")
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if not path.is_file():
            raise ValueError(
                "Briefing storage must be an ordinary private file."
            ) from None
    else:
        os.close(descriptor)
    private_file(path)
    with _connection(path) as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS briefing_drafts (
                id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                owner_username TEXT NOT NULL,
                reviewer_id TEXT,
                reviewer_username TEXT,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                method TEXT NOT NULL CHECK(method IN ('source', 'ai')),
                model TEXT,
                sources TEXT NOT NULL,
                citation_ids TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK(revision > 0),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS briefing_owner ON briefing_drafts(owner_id);
            CREATE INDEX IF NOT EXISTS briefing_reviewer ON briefing_drafts(reviewer_id);
            CREATE TABLE IF NOT EXISTS briefing_requests (
                owner_id TEXT NOT NULL,
                request_token TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending', 'completed', 'failed')),
                draft_id TEXT REFERENCES briefing_drafts(id),
                created_at TEXT NOT NULL,
                PRIMARY KEY(owner_id, request_token)
            );
            """)
        workflow.initialize(connection)


def meetings(corpus, *, keep=None, oldest_first=False):
    """Keep at most fifty public listings after optional local date filtering."""
    direction = "ASC" if oldest_first else "DESC"
    with _connection(corpus, readonly=True) as connection:
        rows = connection.execute(
            """SELECT s.source_id, s.title, s.url, s.metadata, s.fetched_at, s.version,
                      (SELECT COUNT(*) FROM civic_sources a
                       WHERE json_extract(a.metadata, '$.kind')='agenda_item'
                         AND json_extract(a.metadata, '$.event_id')=
                             json_extract(s.metadata, '$.event_id')) AS agenda_count
               FROM civic_sources s WHERE json_extract(s.metadata, '$.kind')='meeting'
               ORDER BY json_extract(s.metadata, '$.meeting_date') """
            + direction
            + ", julianday(json_extract(s.metadata,'$.meeting_starts_at')) "
            + direction
            + ", s.source_id"
        )
        selected = []
        for row in rows:
            decoded = {**dict(row), "metadata": json.loads(row["metadata"])}
            if keep is None or keep(decoded):
                selected.append(decoded)
                if len(selected) == LIST_LIMIT:
                    break
    return selected


def evidence(corpus, meeting_id):
    """Select one meeting and at most four agenda chunks linked by official ID."""
    with _connection(corpus, readonly=True) as connection:
        connection.execute("BEGIN")
        meeting = connection.execute(
            "SELECT metadata FROM civic_sources WHERE source_id=? "
            "AND json_extract(metadata, '$.kind')='meeting'",
            (meeting_id,),
        ).fetchone()
        if meeting is None:
            raise ValueError("Choose an imported council meeting.")
        event_id = json.loads(meeting["metadata"]).get("event_id")
        if isinstance(event_id, bool) or not isinstance(event_id, int):
            raise ValueError("The selected meeting lacks a verified event identity.")
        rows = connection.execute(
            """SELECT c.chunk_id FROM civic_chunks c JOIN civic_sources s
                 ON s.source_id=c.source_id AND s.version=c.version
               WHERE s.source_id=? ORDER BY c.ordinal LIMIT 1""",
            (meeting_id,),
        ).fetchall()
        rows += connection.execute(
            """SELECT c.chunk_id FROM civic_chunks c JOIN civic_sources s
                 ON s.source_id=c.source_id AND s.version=c.version
               WHERE json_extract(s.metadata, '$.kind')='agenda_item'
                 AND json_extract(s.metadata, '$.event_id')=?
               ORDER BY s.source_id, c.ordinal LIMIT ?""",
            (event_id, MAX_SOURCES - 1),
        ).fetchall()
    if not rows or not rows[0]["chunk_id"].startswith(meeting_id + "-v"):
        raise ValueError("The selected meeting has no saved source passage.")
    chunks = civic_store.get_chunks(corpus, [row["chunk_id"] for row in rows])
    if len(chunks) != len(rows):
        raise BriefingConflict("Source records changed. Choose the meeting again.")
    return chunks


def source_changes(corpus, snapshots):
    """A new fetch timestamp alone does not change the preserved source version."""
    current = {
        row["chunk_id"]: row
        for row in civic_store.get_chunks(
            corpus, [row["chunk_id"] for row in snapshots]
        )
    }
    return sorted(
        {
            row["source_id"]
            for row in snapshots
            if row["chunk_id"] not in current
            or any(
                row[key] != current[row["chunk_id"]][key]
                for key in ("content_hash", "source_hash", "version")
            )
        }
    )


def reviewer(settings, username, *, owner_id=None):
    """Resolve only a supplied exact Civic username; never expose a directory."""
    if not username:
        return None
    with database.connect(settings) as connection:
        row = connection.execute(
            "SELECT id, username FROM users WHERE username=?", (username,)
        ).fetchone()
    if row is None:
        raise ValueError(
            "Enter an existing Civic reviewer username, or leave it blank."
        )
    if row["id"] == owner_id:
        raise ValueError(
            "Choose a separate Civic reviewer; owners cannot review themselves."
        )
    return dict(row)


def reserve(path, owner_id, values):
    """Claim a form nonce before work; replay never launches a second model call."""
    payload_hash = hashlib.sha256(
        json.dumps(
            {key: values[key] for key in ("meeting_id", "mode", "reviewer_username")},
            sort_keys=True,
        ).encode()
    ).hexdigest()
    with _connection(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute(
            "SELECT * FROM briefing_requests WHERE owner_id=? AND request_token=?",
            (owner_id, values["request_token"]),
        ).fetchone()
        if previous:
            if previous["payload_hash"] != payload_hash:
                raise BriefingConflict(
                    "This form was already used for another request."
                )
            if previous["state"] == "completed":
                return previous["draft_id"]
            raise BriefingConflict(
                "This request was already started. Check your drafts, or use a new "
                "form to try again. No automatic retry was made."
            )
        connection.execute(
            "INSERT INTO briefing_requests VALUES (?, ?, ?, 'pending', NULL, ?)",
            (owner_id, values["request_token"], payload_hash, _now()),
        )
    return None


def fail_request(path, owner_id, token):
    """Failed/abandoned nonces cannot silently repeat potentially paid work."""
    with _connection(path) as connection:
        connection.execute(
            "UPDATE briefing_requests SET state='failed' "
            "WHERE owner_id=? AND request_token=? AND state='pending'",
            (owner_id, token),
        )


def complete(path, owner_id, token, draft):
    """Save the immutable snapshot and completed replay pointer atomically."""
    if draft["reviewer_id"] == owner_id:
        raise ValueError("Choose a separate Civic reviewer.")
    identifier, now = str(uuid4()), _now()
    with _connection(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        pending = connection.execute(
            "SELECT state FROM briefing_requests WHERE owner_id=? AND request_token=?",
            (owner_id, token),
        ).fetchone()
        if pending is None or pending["state"] != "pending":
            raise BriefingConflict("This request cannot be saved again.")
        connection.execute(
            """INSERT INTO briefing_drafts VALUES
               (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                identifier,
                owner_id,
                draft["owner_username"],
                draft["reviewer_id"],
                draft["reviewer_username"],
                draft["title"],
                draft["body"],
                draft["method"],
                draft["model"],
                json.dumps(draft["sources"], sort_keys=True),
                json.dumps(draft["citation_ids"]),
                now,
                now,
            ),
        )
        connection.execute(
            "UPDATE briefing_requests SET state='completed', draft_id=? "
            "WHERE owner_id=? AND request_token=?",
            (identifier, owner_id, token),
        )
        workflow.reset(connection, identifier)
    return identifier


def drafts(path, user_id):
    """List only the latest fifty owned/explicitly shared private draft summaries."""
    with _connection(path, readonly=True) as connection:
        rows = connection.execute(
            """SELECT id, owner_id, owner_username, reviewer_id, reviewer_username,
                      title, method, revision, created_at, updated_at
               FROM briefing_drafts WHERE owner_id=? OR reviewer_id=?
               ORDER BY updated_at DESC, id LIMIT ?""",
            (user_id, user_id, LIST_LIMIT),
        ).fetchall()
        states = {row["id"]: workflow.state(connection, row["id"]) for row in rows}
    return [
        {
            **dict(row),
            "status": workflow.STATES[states[row["id"]]["state"]],
            "workflow": states[row["id"]],
            "can_edit": row["owner_id"] == user_id,
            "shared": row["owner_id"] != user_id,
        }
        for row in rows
    ]


def get_draft(path, identifier, user_id):
    """A guessed ID or an administrator role never grants access to another draft."""
    with _connection(path, readonly=True) as connection:
        row = connection.execute(
            "SELECT * FROM briefing_drafts WHERE id=? "
            "AND (owner_id=? OR reviewer_id=?)",
            (identifier, user_id, user_id),
        ).fetchone()
        current_workflow = workflow.state(connection, identifier) if row else None
    if row is None:
        return None
    return {
        **dict(row),
        "sources": json.loads(row["sources"]),
        "citation_ids": json.loads(row["citation_ids"]),
        "status": workflow.STATES[current_workflow["state"]],
        "workflow": current_workflow,
    }


def update(path, identifier, owner_id, values):
    """Edits never replace source snapshots, provenance, ownership or AI metadata."""
    if values["reviewer_id"] == owner_id:
        raise ValueError("Choose a separate Civic reviewer.")
    with _connection(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        result = connection.execute(
            """UPDATE briefing_drafts SET title=?, body=?, reviewer_id=?,
                      reviewer_username=?, revision=revision+1, updated_at=?
               WHERE id=? AND owner_id=? AND revision=?""",
            (
                values["title"],
                values["body"],
                values["reviewer_id"],
                values["reviewer_username"],
                _now(),
                identifier,
                owner_id,
                values["revision"],
            ),
        )
        if result.rowcount == 1:
            workflow.reset(connection, identifier)
        return result.rowcount == 1


def transition(path, corpus, identifier, actor, values):
    """Serialize source checks through the decision commit, including WAL writers.

    The corpus reserved transaction changes no source rows. Together with the
    ordinary import lock it prevents a source writer from committing between
    source validation and the private/public workflow commit.
    """
    if values["action"] in {"withdraw", "request_changes"}:
        _transition(path, None, identifier, actor, values)
        return
    with civic_refresh.writer_lock(corpus), _connection(corpus) as source:
        source.execute("BEGIN IMMEDIATE")
        _transition(path, source, identifier, actor, values)


def _transition(path, source, identifier, actor, values):
    with _connection(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM briefing_drafts WHERE id=? "
            "AND (owner_id=? OR reviewer_id=?)",
            (identifier, actor, actor),
        ).fetchone()
        if row is None:
            raise PermissionError("Briefing not found.")
        try:
            workflow.apply(connection, source, row, actor, values)
        except workflow.WorkflowConflict as failure:
            raise BriefingConflict(str(failure)) from None


def published(path, identifier=None):
    """Read only sanitized active publication snapshots, never draft identifiers."""
    with _connection(path, readonly=True) as connection:
        return workflow.publications(connection, identifier=identifier)
