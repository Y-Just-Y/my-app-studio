"""Private review decisions and explicitly published, immutable public snapshots."""

from datetime import datetime, timezone
import json
from uuid import uuid4

STATES = {
    "draft": "Draft",
    "in_review": "In review",
    "changes_requested": "Changes requested",
    "approved": "Approved",
    "published": "Published",
}
SOURCE_FIELDS = (
    "chunk_id",
    "source_id",
    "title",
    "heading",
    "text",
    "url",
    "version",
    "content_hash",
    "source_hash",
    "fetched_at",
    "source_updated_at",
)
SOURCE_METADATA = (
    "kind",
    "event_id",
    "event_item_id",
    "meeting_date",
    "meeting_time",
    "meeting_starts_at",
    "timezone",
    "location",
    "status",
)


class WorkflowConflict(ValueError):
    """A stale revision, source or workflow state requires a fresh decision."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def initialize(connection):
    """Add tables only; preserve the original fourteen-column draft schema."""
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS briefing_workflow (
            draft_id TEXT PRIMARY KEY REFERENCES briefing_drafts(id),
            state TEXT NOT NULL CHECK(state IN
                ('draft','in_review','changes_requested','approved','published')),
            review_note TEXT NOT NULL DEFAULT '',
            submitted_at TEXT, reviewed_at TEXT,
            approved_revision INTEGER, public_id TEXT
        );
        CREATE TABLE IF NOT EXISTS briefing_publications (
            public_id TEXT PRIMARY KEY,
            draft_id TEXT NOT NULL REFERENCES briefing_drafts(id),
            snapshot TEXT NOT NULL, published_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS briefing_publication_draft
            ON briefing_publications(draft_id);
        """)


def state(connection, identifier):
    """Older drafts remain drafts without a destructive migration/backfill."""
    row = connection.execute(
        "SELECT state,review_note,submitted_at,reviewed_at,approved_revision,public_id "
        "FROM briefing_workflow WHERE draft_id=?",
        (identifier,),
    ).fetchone()
    return (
        dict(row)
        if row
        else {
            "state": "draft",
            "review_note": "",
            "submitted_at": None,
            "reviewed_at": None,
            "approved_revision": None,
            "public_id": None,
        }
    )


def _save(connection, identifier, workflow):
    connection.execute(
        """INSERT INTO briefing_workflow VALUES(?,?,?,?,?,?,?)
           ON CONFLICT(draft_id) DO UPDATE SET state=excluded.state,
             review_note=excluded.review_note, submitted_at=excluded.submitted_at,
             reviewed_at=excluded.reviewed_at,
             approved_revision=excluded.approved_revision,
             public_id=excluded.public_id""",
        (
            identifier,
            *(
                workflow[key]
                for key in (
                    "state",
                    "review_note",
                    "submitted_at",
                    "reviewed_at",
                    "approved_revision",
                    "public_id",
                )
            ),
        ),
    )


def reset(connection, identifier):
    """Edits atomically clear approval and public visibility, retaining feedback."""
    workflow = state(connection, identifier)
    workflow.update(state="draft", approved_revision=None, public_id=None)
    _save(connection, identifier, workflow)


def permissions(draft, user_id, *, stale=False):
    """Roles come from exact identities; administrator status adds no authority."""
    workflow = draft["workflow"]
    owner = draft["owner_id"] == user_id
    reviewer = user_id == draft["reviewer_id"] and not owner
    assigned = bool(draft["reviewer_id"] and draft["reviewer_id"] != draft["owner_id"])
    return {
        "can_submit": owner
        and assigned
        and not stale
        and workflow["state"] in {"draft", "changes_requested"},
        "can_review": reviewer and workflow["state"] == "in_review",
        "can_publish": owner
        and not stale
        and workflow["state"] == "approved"
        and workflow["approved_revision"] == draft["revision"],
        "can_withdraw": owner and workflow["state"] == "published",
    }


def _source_check(connection, snapshots):
    for snapshot in snapshots:
        row = connection.execute(
            """SELECT c.content_hash, s.content_hash AS source_hash, s.version
               FROM civic_chunks c JOIN civic_sources s
                 ON c.source_id=s.source_id AND c.version=s.version
               WHERE c.chunk_id=? AND c.source_id=?""",
            (snapshot["chunk_id"], snapshot["source_id"]),
        ).fetchone()
        if row is None or any(
            row[key] != snapshot[key]
            for key in (
                "content_hash",
                "source_hash",
                "version",
            )
        ):
            raise WorkflowConflict(
                "Source records changed. Create a new briefing from the current "
                "meeting before requesting review or publication."
            )


def _public_snapshot(draft, identifier, now):
    sources = []
    for row in json.loads(draft["sources"]):
        source = {key: row.get(key) for key in SOURCE_FIELDS}
        source["metadata"] = {
            key: row["metadata"][key]
            for key in SOURCE_METADATA
            if key in row.get("metadata", {})
        }
        sources.append(source)
    return {
        "id": identifier,
        "title": draft["title"],
        "body": draft["body"],
        "method": draft["method"],
        "model": draft["model"],
        "sources": sources,
        "citation_ids": json.loads(draft["citation_ids"]),
        "revision": draft["revision"],
        "published_at": now,
    }


def _authorize(draft, actor, action):
    owner = actor == draft["owner_id"]
    if (action in {"submit", "publish", "withdraw"} and not owner) or (
        action in {"approve", "request_changes"}
        and (owner or actor != draft["reviewer_id"])
    ):
        raise PermissionError("Briefing not found.")


def _validate_action(draft, workflow, values):
    action = values["action"]
    allowed = {
        "submit": {"draft", "changes_requested"},
        "approve": {"in_review"},
        "request_changes": {"in_review"},
        "publish": {"approved"},
        "withdraw": {"published"},
    }
    if (
        draft["revision"] != values["revision"]
        or workflow["state"] not in allowed[action]
    ):
        raise WorkflowConflict(
            "This briefing changed. Reload its current revision before deciding."
        )
    if action == "submit" and (
        not draft["reviewer_id"] or draft["reviewer_id"] == draft["owner_id"]
    ):
        raise WorkflowConflict(
            "Assign a separate existing Civic reviewer before submitting."
        )
    if action == "approve" and values.get("sources_checked") != "yes":
        raise ValueError("Confirm that you checked the cited sources before approving.")
    if action == "publish" and (
        values.get("ack_public") != "yes"
        or workflow["approved_revision"] != draft["revision"]
    ):
        raise ValueError(
            "Confirm public visibility for this approved revision before publishing."
        )


def apply(connection, corpus, draft, actor, values):
    """Run inside both reserved SQLite transactions, with no model/network work."""
    _authorize(draft, actor, values["action"])
    workflow = state(connection, draft["id"])
    _validate_action(draft, workflow, values)
    action, now = values["action"], _now()
    if action in {"submit", "approve", "publish"}:
        _source_check(corpus, json.loads(draft["sources"]))
    if action == "submit":
        workflow.update(
            state="in_review",
            submitted_at=now,
            reviewed_at=None,
            approved_revision=None,
            public_id=None,
        )
    elif action in {"approve", "request_changes"}:
        workflow.update(
            state="approved" if action == "approve" else "changes_requested",
            review_note=values.get("review_note", ""),
            reviewed_at=now,
            approved_revision=draft["revision"] + 1 if action == "approve" else None,
        )
    elif action == "publish":
        identifier = str(uuid4())
        snapshot = _public_snapshot(draft, identifier, now)
        connection.execute(
            "INSERT INTO briefing_publications VALUES(?,?,?,?)",
            (identifier, draft["id"], json.dumps(snapshot, sort_keys=True), now),
        )
        workflow.update(state="published", public_id=identifier)
    else:
        workflow.update(state="draft", public_id=None, approved_revision=None)
    connection.execute(
        "UPDATE briefing_drafts SET revision=revision+1,updated_at=? WHERE id=?",
        (now, draft["id"]),
    )
    _save(connection, draft["id"], workflow)


def publications(connection, *, identifier=None):
    """Only active published snapshots; never return private linking columns."""
    query = (
        "SELECT p.snapshot FROM briefing_publications p JOIN briefing_workflow w "
        "ON w.public_id=p.public_id AND w.draft_id=p.draft_id "
        "WHERE w.state='published'"
    )
    arguments = ()
    if identifier is not None:
        query += " AND p.public_id=?"
        arguments = (identifier,)
    query += " ORDER BY p.published_at DESC,p.public_id LIMIT 50"
    rows = [json.loads(row["snapshot"]) for row in connection.execute(query, arguments)]
    if identifier is not None:
        return rows[0] if rows else None
    return [
        {key: row[key] for key in ("id", "title", "method", "revision", "published_at")}
        for row in rows
    ]
