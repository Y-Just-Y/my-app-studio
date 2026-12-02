"""Private briefing workflows use isolated accounts/corpus and mocked AI only."""

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
import re
import sqlite3
from types import SimpleNamespace
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app import civic_ai, civic_briefing_workflow, civic_briefings
from app import civic_limits, civic_refresh, civic_store, civic_usage
from app import database, security
from app.main import create_app

PASSPHRASE = "isolated briefing test passphrase 42"


@pytest.fixture(name="desk")
def fixture_desk(settings, monkeypatch):
    """Never load dotenv, use a real key, or contact a provider in this suite."""
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("CIVIC_AI_ENABLED", "0")

    def no_network(*_args, **_kwargs):
        raise AssertionError("Briefing tests must not make model or embedding calls.")

    monkeypatch.setattr(civic_ai, "_request", no_network)
    monkeypatch.setattr(civic_ai, "embed_texts", no_network)
    application = create_app(settings)
    users = {
        name: security.signup(settings, name, PASSPHRASE)
        for name in ("draft_owner", "draft_reviewer", "other_member")
    }
    common = {
        "url": "https://webapi.legistar.com/v1/newark/events/42",
        "heading": "Controlled meeting fixture",
        "fetched_at": "2026-11-30T12:00:00+00:00",
    }
    documents = [
        {
            **common,
            "source_id": "newark-meeting-42",
            "title": "Controlled Municipal Council meeting — November 24, 2026",
            "text": "The controlled meeting is scheduled November 24, 2026 at "
            "6:30 PM America/New_York in the Council Chamber. A listing does not "
            "establish occurrence or final passage.",
            "metadata": {
                "kind": "meeting",
                "event_id": 42,
                "meeting_date": "2026-11-24",
                "meeting_time": "6:30 PM",
                "timezone": "America/New_York",
                "location": "Council Chamber",
            },
        }
    ]
    for index in range(6):
        documents.append(
            {
                **common,
                "source_id": f"newark-agenda-fixture-{index}",
                "title": f"Controlled linked agenda {index}",
                "text": f"Controlled agenda topic {index}; passage is not proof of a vote.",
                "metadata": {"kind": "agenda_item", "event_id": 42},
            }
        )
    documents.append(
        {
            **common,
            "source_id": "unrelated-agenda",
            "title": "Unrelated meeting agenda",
            "text": "Unrelated agenda must not enter the selected briefing.",
            "metadata": {"kind": "agenda_item", "event_id": 99},
        }
    )
    civic_store.upsert_documents(application.state.civic_database, documents)
    path = settings.database.parent / "briefings.sqlite3"
    with TestClient(application, base_url=settings.origin) as client:
        yield SimpleNamespace(
            app=application,
            client=client,
            users=users,
            settings=settings,
            documents=documents,
            path=path,
            corpus=application.state.civic_database,
        )


def _csrf(client):
    return client.get("/api/csrf").json()["csrf_token"]


def _login(desk, username="draft_owner"):
    response = desk.client.post(
        "/api/login",
        json={"username": username, "password": PASSPHRASE},
        headers={"X-CSRF-Token": _csrf(desk.client)},
    )
    assert response.status_code == 200


def _create(desk, *, mode="source", reviewer="", token=None):
    form = {
        "csrf_token": _csrf(desk.client),
        "meeting_id": "newark-meeting-42",
        "mode": mode,
        "reviewer_username": reviewer,
        "request_token": token or str(uuid4()),
    }
    return desk.client.post("/briefings", data=form, follow_redirects=False), form


def _edit(desk, location, **changes):
    form = {
        "csrf_token": _csrf(desk.client),
        "title": "My revised private briefing",
        "body": "My unsaved/private interpretation for review.",
        "reviewer_username": "",
        "revision": "1",
    }
    form.update(changes)
    return desk.client.post(location, data=form, follow_redirects=False)


def _enable_ai(desk, monkeypatch, generator):
    desk.app.state.civic_allow_ai = True
    monkeypatch.setattr(civic_ai, "configuration_status", lambda: {"configured": True})
    monkeypatch.setattr(civic_ai, "generate_answer", generator)


def _supported(chunks):
    return {
        "answer": "Mocked summary: the controlled schedule lists the Council Chamber.",
        "citation_ids": [chunks[0]["chunk_id"]],
        "insufficient_evidence": False,
        "model": "mocked-briefing-provider",
    }


def test_public_choices_never_expose_private_drafts(desk):
    response = desk.client.get("/briefings")
    assert response.status_code == 200
    assert response.context["drafts"] == []
    assert response.context["meetings"][0]["source_id"] == "newark-meeting-42"
    assert response.context["meetings"][0]["agenda_count"] == 6
    assert "draft_reviewer" not in response.text
    assert _create(desk)[0].status_code == 401
    assert (
        desk.client.get("/briefings/unknown", follow_redirects=False).status_code == 303
    )


@pytest.mark.parametrize(
    "query,selected",
    [
        ("meeting=newark-meeting-42", "newark-meeting-42"),
        ("meeting=not-saved", ""),
        ("meeting=newark-meeting-42&meeting=newark-meeting-42", ""),
        ("meeting=unrelated-agenda", ""),
    ],
)
def test_meeting_profile_preselection_never_creates_a_draft(desk, query, selected):
    """A link may preselect one saved meeting, never create or pay for a draft."""
    _login(desk)
    corpus_before = civic_store.snapshot(desk.corpus)
    with sqlite3.connect(desk.path) as connection:
        before = connection.execute("SELECT COUNT(*) FROM briefing_drafts").fetchone()
    response = desk.client.get("/briefings?" + query)
    assert response.status_code == 200
    assert response.context["form"]["meeting_id"] == selected
    assert response.context["form"]["mode"] == "source"
    assert "/sources/records/newark-meeting-42?version=1" in response.text
    with sqlite3.connect(desk.path) as connection:
        assert (
            connection.execute("SELECT COUNT(*) FROM briefing_drafts").fetchone()
            == before
        )
    assert civic_store.snapshot(desk.corpus) == corpus_before


def test_source_creation_is_bounded_persistent_and_separate(desk):
    _login(desk)
    before = civic_store.snapshot(desk.corpus)
    response, _ = _create(desk)
    assert response.status_code == 303
    detail = desk.client.get(response.headers["location"])
    draft = detail.context["draft"]
    assert draft["status"] == "Draft" and draft["method"] == "source"
    assert draft["model"] is None and draft["revision"] == 1
    assert draft["owner_id"] == desk.users["draft_owner"]["id"]
    assert draft["owner_username"] == "draft_owner"
    assert draft["reviewer_username"] is None
    assert len(draft["sources"]) == 5
    assert all(row["metadata"]["event_id"] == 42 for row in draft["sources"])
    assert all(row["chunk_id"] in draft["body"] for row in draft["sources"])
    assert (
        "Council Chamber" in draft["body"]
        and "Controlled agenda topic 0" in draft["body"]
    )
    assert "Unrelated agenda" not in draft["body"]
    assert civic_store.snapshot(desk.corpus) == before
    civic_briefings.initialize(desk.path)
    assert civic_briefings.get_draft(desk.path, draft["id"], draft["owner_id"]) == draft
    if os.name != "nt":
        assert desk.path.stat().st_mode & 0o077 == 0
    assert desk.path != desk.settings.database and desk.path != desk.corpus


def test_owner_and_exact_reviewer_only_no_administrator_bypass(desk):
    _login(desk)
    response, _ = _create(desk, reviewer="draft_reviewer")
    location = response.headers["location"]
    _login(desk, "draft_reviewer")
    review = desk.client.get(location)
    assert review.status_code == 200 and review.context["can_edit"] is False
    assert _edit(desk, location).status_code == 404
    assert desk.client.get("/briefings").context["drafts"][0]["shared"] is True
    database.set_role(desk.settings, "other_member", "admin")
    _login(desk, "other_member")
    assert desk.client.get(location).status_code == 404
    assert _edit(desk, location).status_code == 404
    assert desk.client.get("/briefings").context["drafts"] == []


def test_owner_edits_prose_and_revokes_reviewer_without_changing_evidence(desk):
    _login(desk)
    response, _ = _create(desk, reviewer="draft_reviewer")
    location = response.headers["location"]
    original = desk.client.get(location).context["draft"]
    assert _edit(desk, location).status_code == 303
    changed = desk.client.get(location).context["draft"]
    assert changed["revision"] == 2 and changed["body"] != original["body"]
    for key in (
        "sources",
        "citation_ids",
        "owner_id",
        "owner_username",
        "method",
        "model",
    ):
        assert changed[key] == original[key]
    assert not civic_store.search(desk.corpus, "private interpretation")
    _login(desk, "draft_reviewer")
    assert desk.client.get(location).status_code == 404


def test_conflict_preserves_unsaved_text_and_stale_revision(desk):
    _login(desk)
    response, _ = _create(desk)
    location = response.headers["location"]
    assert _edit(desk, location, body="First saved edit").status_code == 303
    response = _edit(desk, location, body="Second tab unsaved text", title="Second tab")
    assert response.status_code == 409
    assert response.context["draft"]["body"] == "First saved edit"
    assert response.context["draft"]["revision"] == 2
    assert response.context["form"]["body"] == "Second tab unsaved text"
    assert response.context["form"]["revision"] == "1"
    assert response.context["conflict"] is True
    assert "Second tab unsaved text" in response.text
    assert _edit(desk, location, body="Second tab unsaved text").status_code == 409


def test_edited_html_is_plain_text_for_owner_and_read_only_reviewer(desk):
    _login(desk)
    response, _ = _create(desk, reviewer="draft_reviewer")
    location = response.headers["location"]
    title = "<script>alert(1)</script>"
    body = "</textarea><script>alert(2)</script><img src=x onerror=alert(3)>"
    assert (
        _edit(
            desk, location, title=title, body=body, reviewer_username="draft_reviewer"
        ).status_code
        == 303
    )
    owner_page = desk.client.get(location)
    assert owner_page.context["draft"]["body"] == body
    _login(desk, "draft_reviewer")
    reviewer_page = desk.client.get(location)
    assert reviewer_page.context["can_edit"] is False
    for page in (owner_page, reviewer_page):
        assert title not in page.text and body not in page.text
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text
        assert "&lt;/textarea&gt;&lt;script&gt;alert(2)&lt;/script&gt;" in page.text
        assert "&lt;img src=x onerror=alert(3)&gt;" in page.text


def test_csrf_and_input_boundaries_precede_mutation(desk):
    _login(desk)
    response, form = _create(desk)
    location = response.headers["location"]
    bad = {**form, "request_token": str(uuid4()), "csrf_token": "wrong"}
    assert desk.client.post("/briefings", data=bad).status_code == 403
    assert _edit(desk, location, csrf_token="wrong").status_code == 403
    assert _edit(desk, location, title="x" * 201).status_code == 422
    assert _edit(desk, location, body="x" * 12_001).status_code == 422
    assert _edit(desk, location, owner_id="other_member").status_code == 422
    assert desk.client.get(location).context["draft"]["revision"] == 1
    duplicates = urlencode(list(form.items()) + [("mode", "ai")])
    assert (
        desk.client.post(
            "/briefings",
            content=duplicates,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ).status_code
        == 422
    )
    assert (
        desk.client.post(
            "/briefings",
            content=b"x" * 160_001,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ).status_code
        == 413
    )


@pytest.mark.parametrize("username", ["DRAFT_REVIEWER", "nonexistent_reviewer"])
def test_reviewer_must_be_an_explicit_exact_civic_username(desk, username):
    _login(desk)
    response, _ = _create(desk, reviewer=username)
    assert response.status_code == 422
    assert civic_briefings.drafts(desk.path, desk.users["draft_owner"]["id"]) == []
    assert response.context["form"]["reviewer_username"] == username


@pytest.mark.parametrize("change_text", [False, True])
def test_saved_source_snapshot_is_immutable_and_changes_are_flagged(desk, change_text):
    _login(desk)
    response, _ = _create(desk)
    location = response.headers["location"]
    original = desk.client.get(location).context["draft"]
    updated = deepcopy(desk.documents[0])
    updated["fetched_at"] = "2026-12-01T12:00:00+00:00"
    if change_text:
        updated["text"] = "The corrected fixture now lists the Annex."
    civic_store.upsert_documents(desk.corpus, [updated])
    detail = desk.client.get(location)
    assert detail.context["draft"]["sources"] == original["sources"]
    assert detail.context["source_changes"] == (
        ["newark-meeting-42"] if change_text else []
    )


def test_ai_is_opt_in_bounded_uses_shared_limits_and_replay_calls_once(
    desk, monkeypatch
):
    _login(desk)
    calls = []

    def mocked_generator(question, chunks):
        calls.append((question, chunks))
        assert len(chunks) == 5 and all(
            row["metadata"]["event_id"] == 42 for row in chunks
        )
        assert "draft_owner" not in question and "draft_reviewer" not in question
        with pytest.raises(HTTPException) as busy:
            with civic_limits.one_request():
                pass
        assert busy.value.status_code == 429
        return _supported(chunks)

    _enable_ai(desk, monkeypatch, mocked_generator)
    response, form = _create(desk, mode="ai")
    assert response.status_code == 303
    draft = desk.client.get(response.headers["location"]).context["draft"]
    assert draft["method"] == "ai" and draft["model"] == "mocked-briefing-provider"
    assert draft["citation_ids"] == [draft["sources"][0]["chunk_id"]]
    replay = desk.client.post("/briefings", data=form, follow_redirects=False)
    assert (
        replay.status_code == 303
        and replay.headers["location"] == response.headers["location"]
    )
    assert len(calls) == 1
    with sqlite3.connect(desk.corpus.with_name("civic-limits.sqlite3")) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM ai_usage_requests WHERE purpose='briefing' "
                "AND account_id=? AND state='completed'",
                (desk.users["draft_owner"]["id"],),
            ).fetchone()[0]
            == 1
        )
    mismatch = desk.client.post("/briefings", data={**form, "mode": "source"})
    assert mismatch.status_code == 409 and len(calls) == 1


@pytest.mark.parametrize(
    "invalid", ["foreign", "insufficient", "empty", "padded", "malformed"]
)
def test_invalid_or_unsupported_ai_output_is_not_saved(desk, monkeypatch, invalid):
    _login(desk)
    calls = []

    def mocked_generator(_question, chunks):
        calls.append(1)
        result = _supported(chunks)
        if invalid == "foreign":
            result["citation_ids"] = ["other-event-chunk"]
        elif invalid == "insufficient":
            result.update(insufficient_evidence=True, citation_ids=[])
        elif invalid == "empty":
            result["answer"] = ""
        elif invalid == "padded":
            result["answer"] = " " * 6000 + "Over the response bound."
        else:
            return None
        return result

    _enable_ai(desk, monkeypatch, mocked_generator)
    response, form = _create(desk, mode="ai")
    assert response.status_code == 503
    assert civic_briefings.drafts(desk.path, desk.users["draft_owner"]["id"]) == []
    assert response.context["form"]["request_token"] != form["request_token"]
    assert desk.client.post("/briefings", data=form).status_code == 409
    assert len(calls) == 1


def test_source_changed_during_mocked_generation_is_not_saved_or_retried(
    desk, monkeypatch
):
    _login(desk)
    calls = []

    def mocked_generator(_question, chunks):
        calls.append(1)
        updated = deepcopy(desk.documents[0])
        updated["text"] = "Corrected fixture schedule in the Annex."
        civic_store.upsert_documents(desk.corpus, [updated])
        return _supported(chunks)

    _enable_ai(desk, monkeypatch, mocked_generator)
    response, form = _create(desk, mode="ai")
    assert response.status_code == 409
    assert "Source records changed" in response.text
    assert civic_briefings.drafts(desk.path, desk.users["draft_owner"]["id"]) == []
    assert desk.client.post("/briefings", data=form).status_code == 409
    assert len(calls) == 1


def test_pending_nonce_and_daily_ceiling_prevent_model_calls(desk, monkeypatch):
    _login(desk)
    calls = []
    _enable_ai(desk, monkeypatch, lambda *_args: calls.append(1))
    token = str(uuid4())
    civic_briefings.reserve(
        desk.path,
        desk.users["draft_owner"]["id"],
        {
            "meeting_id": "newark-meeting-42",
            "mode": "ai",
            "reviewer_username": "",
            "request_token": token,
        },
    )
    assert _create(desk, mode="ai", token=token)[0].status_code == 409
    for index in range(30):
        # Distinct controlled account/client identities fill the shared paid ledger.
        # No provider call is made by these completed request scopes.
        fingerprint = hashlib.sha256(f"controlled-{index}".encode()).hexdigest()
        with civic_usage.request_scope(
            desk.corpus,
            account_id=str(uuid4()),
            client_id=fingerprint,
            request_token=str(uuid4()),
            purpose="briefing",
            fingerprint=fingerprint,
        ):
            pass
    response, _ = _create(desk, mode="ai")
    assert response.status_code == 429
    assert "Retry-After" in response.headers
    assert not calls


def test_ai_disabled_and_provider_failure_are_truthful(desk, monkeypatch):
    _login(desk)
    assert _create(desk, mode="ai")[0].status_code == 503

    def failing_provider(*_args):
        raise civic_ai.ModelServiceError("synthetic-private-upstream-detail")

    _enable_ai(desk, monkeypatch, failing_provider)
    response, _ = _create(desk, mode="ai")
    assert response.status_code == 503
    assert "synthetic-private-upstream-detail" not in response.text
    assert civic_briefings.drafts(desk.path, desk.users["draft_owner"]["id"]) == []


def _decision(desk, location, decision, version, **changes):
    form = {
        "csrf_token": _csrf(desk.client),
        "action": decision,
        "revision": str(version),
        "review_note": "",
    }
    form.update(changes)
    return desk.client.post(location + "/workflow", data=form, follow_redirects=False)


def _draft(desk, location):
    return desk.client.get(location).context["draft"]


def _reviewable(desk):
    _login(desk)
    response, _ = _create(desk, reviewer="draft_reviewer")
    location = response.headers["location"]
    assert _decision(desk, location, "submit", 1).status_code == 303
    return location


def _approved(desk):
    location = _reviewable(desk)
    _login(desk, "draft_reviewer")
    assert (
        _decision(desk, location, "approve", 2, sources_checked="yes").status_code
        == 303
    )
    _login(desk)
    return location


def _published(desk):
    location = _approved(desk)
    assert _decision(desk, location, "publish", 3, ack_public="yes").status_code == 303
    draft = _draft(desk, location)
    return location, "/briefings/published/" + draft["workflow"]["public_id"]


def test_old_fourteen_column_database_migrates_additively_without_data_loss(
    desk, tmp_path
):
    _login(desk)
    response, _ = _create(desk, reviewer="draft_reviewer")
    original = _draft(desk, response.headers["location"])
    legacy = tmp_path / "old-briefings.sqlite3"
    with sqlite3.connect(desk.path) as current, sqlite3.connect(legacy) as old:
        for table in ("briefing_drafts", "briefing_requests"):
            schema = current.execute(
                "SELECT sql FROM sqlite_master WHERE name=?", (table,)
            ).fetchone()[0]
            old.execute(schema)
            rows = current.execute("SELECT * FROM " + table).fetchall()
            old.executemany(
                "INSERT INTO "
                + table
                + " VALUES("
                + ",".join("?" for _ in rows[0])
                + ")",
                rows,
            )
        before = old.execute("SELECT * FROM briefing_drafts").fetchall()
        columns = old.execute("PRAGMA table_info(briefing_drafts)").fetchall()
    civic_briefings.initialize(legacy)
    civic_briefings.initialize(legacy)
    with sqlite3.connect(legacy) as connection:
        assert (
            connection.execute("PRAGMA table_info(briefing_drafts)").fetchall()
            == columns
        )
        assert len(columns) == 14
        assert connection.execute("SELECT * FROM briefing_drafts").fetchall() == before
    restored = civic_briefings.get_draft(legacy, original["id"], original["owner_id"])
    assert (
        restored["workflow"]["state"] == "draft"
        and restored["sources"] == original["sources"]
    )


@pytest.mark.parametrize("admin", [False, True])
def test_owner_cannot_assign_self_as_reviewer_even_when_admin(desk, admin):
    if admin:
        database.set_role(desk.settings, "draft_owner", "admin")
    _login(desk)
    assert _create(desk, reviewer="draft_owner")[0].status_code == 422
    response, _ = _create(desk)
    location = response.headers["location"]
    assert _edit(desk, location, reviewer_username="draft_owner").status_code == 422
    assert _decision(desk, location, "submit", 1).status_code == 409
    assert _draft(desk, location)["revision"] == 1


def test_review_and_explicit_publication_have_separate_authority_and_confirmations(
    desk,
):
    location = _reviewable(desk)
    assert (
        _decision(desk, location, "approve", 2, sources_checked="yes").status_code
        == 404
    )
    _login(desk, "draft_reviewer")
    current = desk.client.get(location)
    assert current.context["workflow_permissions"]["can_review"] is True
    assert current.context["can_edit"] is False
    assert _decision(desk, location, "approve", 2).status_code == 422
    assert (
        _decision(
            desk,
            location,
            "approve",
            2,
            sources_checked="yes",
            review_note="Private source check completed.",
        ).status_code
        == 303
    )
    assert _decision(desk, location, "publish", 3, ack_public="yes").status_code == 404
    _login(desk)
    assert _draft(desk, location)["workflow"]["approved_revision"] == 3
    assert _decision(desk, location, "publish", 3).status_code == 422
    assert civic_briefings.published(desk.path) == []
    assert _decision(desk, location, "publish", 3, ack_public="yes").status_code == 303
    draft = _draft(desk, location)
    assert draft["workflow"]["state"] == "published" and draft["revision"] == 4
    assert draft["workflow"]["public_id"] != draft["id"]


def test_stale_decisions_preserve_note_and_cannot_reuse_approval(desk):
    location = _reviewable(desk)
    _login(desk, "draft_reviewer")
    rejected = _decision(
        desk,
        location,
        "approve",
        1,
        sources_checked="yes",
        review_note="Unsaved review note",
    )
    assert rejected.status_code == 409
    assert rejected.context["workflow_form"]["review_note"] == "Unsaved review note"
    assert rejected.context["workflow_form"]["sources_checked"] == "yes"
    assert rejected.context["workflow_form"]["revision"] == "1"
    assert rejected.context["draft"]["revision"] == 2
    assert (
        _decision(desk, location, "approve", 2, sources_checked="yes").status_code
        == 303
    )
    assert (
        _decision(desk, location, "approve", 2, sources_checked="yes").status_code
        == 409
    )
    _login(desk)
    assert _decision(desk, location, "publish", 2, ack_public="yes").status_code == 409
    assert civic_briefings.published(desk.path) == []


def test_changes_requested_then_edit_and_resubmit_requires_new_review(desk):
    location = _reviewable(desk)
    _login(desk, "draft_reviewer")
    assert (
        _decision(
            desk,
            location,
            "request_changes",
            2,
            review_note="Clarify the selected-source limit.",
        ).status_code
        == 303
    )
    assert _draft(desk, location)["workflow"]["state"] == "changes_requested"
    _login(desk)
    assert (
        _edit(
            desk, location, revision="3", reviewer_username="draft_reviewer"
        ).status_code
        == 303
    )
    current = _draft(desk, location)
    assert current["workflow"]["state"] == "draft"
    assert current["workflow"]["approved_revision"] is None
    assert current["workflow"]["review_note"] == "Clarify the selected-source limit."
    assert _decision(desk, location, "publish", 4, ack_public="yes").status_code == 409
    assert _decision(desk, location, "submit", 4).status_code == 303
    _login(desk, "draft_reviewer")
    assert (
        _decision(desk, location, "approve", 5, sources_checked="yes").status_code
        == 303
    )


@pytest.mark.parametrize("reassign", [False, True])
def test_edit_or_reassignment_withdraws_public_copy_without_mutating_snapshot(
    desk, reassign
):
    location, public_url = _published(desk)
    with sqlite3.connect(desk.path) as connection:
        original = connection.execute(
            "SELECT snapshot FROM briefing_publications"
        ).fetchone()[0]
    reviewer = "other_member" if reassign else "draft_reviewer"
    assert (
        _edit(desk, location, revision="4", reviewer_username=reviewer).status_code
        == 303
    )
    changed = _draft(desk, location)
    assert (
        changed["workflow"]["state"] == "draft"
        and changed["workflow"]["approved_revision"] is None
    )
    assert changed["workflow"]["public_id"] is None
    assert desk.client.get(public_url).status_code == 404
    assert civic_briefings.published(desk.path) == []
    with sqlite3.connect(desk.path) as connection:
        assert (
            connection.execute("SELECT snapshot FROM briefing_publications").fetchone()[
                0
            ]
            == original
        )
    assert _decision(desk, location, "publish", 5, ack_public="yes").status_code == 409
    if reassign:
        _login(desk, "draft_reviewer")
        assert desk.client.get(location).status_code == 404
        assert (
            _decision(desk, location, "approve", 5, sources_checked="yes").status_code
            == 404
        )


def test_owner_can_withdraw_and_old_public_id_is_not_a_draft_alias(desk):
    location, public_url = _published(desk)
    assert _decision(desk, location, "withdraw", 4).status_code == 303
    assert desk.client.get(public_url).status_code == 404
    assert civic_briefings.published(desk.path) == []
    assert _draft(desk, location)["workflow"]["state"] == "draft"
    desk.client.cookies.clear()
    assert desk.client.get("/briefings/published").status_code == 200
    assert desk.client.get(public_url).status_code == 404
    assert (
        desk.client.get(
            "/briefings/published/" + location.rsplit("/", 1)[-1]
        ).status_code
        == 404
    )


@pytest.mark.parametrize("action", ["withdraw", "request_changes"])
def test_withdrawal_or_requesting_changes_remains_available_during_source_refresh(
    desk, action
):
    if action == "withdraw":
        location, _ = _published(desk)
        revision = 4
    else:
        location = _reviewable(desk)
        _login(desk, "draft_reviewer")
        revision = 2
    with civic_refresh.writer_lock(desk.corpus):
        assert _decision(desk, location, action, revision).status_code == 303


@pytest.mark.parametrize("stage", ["submit", "approve", "publish"])
@pytest.mark.parametrize("change", ["version", "source_hash", "chunk_hash"])
def test_changed_source_version_blocks_new_review_decisions_and_publication(
    desk, stage, change
):
    if stage == "submit":
        _login(desk)
        response, _ = _create(desk, reviewer="draft_reviewer")
        location, revision = response.headers["location"], 1
    elif stage == "approve":
        location, revision = _reviewable(desk), 2
        _login(desk, "draft_reviewer")
    else:
        location, revision = _approved(desk), 3
    original = _draft(desk, location)
    if change == "version":
        updated = deepcopy(desk.documents[0])
        updated["text"] = "Corrected fixture record now lists the Annex."
        civic_store.upsert_documents(desk.corpus, [updated])
    else:
        table = "civic_sources" if change == "source_hash" else "civic_chunks"
        with sqlite3.connect(desk.corpus) as connection:
            connection.execute(
                "UPDATE " + table + " SET content_hash=? WHERE source_id=?",
                ("d" * 64, "newark-meeting-42"),
            )
    checks = (
        {"sources_checked": "yes"}
        if stage == "approve"
        else {"ack_public": "yes"} if stage == "publish" else {}
    )
    response = _decision(desk, location, stage, revision, **checks)
    assert response.status_code == 409
    assert response.context["source_changes"] == ["newark-meeting-42"]
    assert _draft(desk, location)["revision"] == original["revision"]
    assert civic_briefings.published(desk.path) == []


def test_refetch_is_allowed_and_later_source_change_warns_without_rewriting_publication(
    desk,
):
    location = _approved(desk)
    refetched = deepcopy(desk.documents[0])
    refetched["fetched_at"] = "2026-12-02T12:00:00+00:00"
    civic_store.upsert_documents(desk.corpus, [refetched])
    assert _decision(desk, location, "publish", 3, ack_public="yes").status_code == 303
    public_url = (
        "/briefings/published/" + _draft(desk, location)["workflow"]["public_id"]
    )
    old = desk.client.get(public_url).context["publication"]
    refetched["text"] = "A later corrected source record."
    civic_store.upsert_documents(desk.corpus, [refetched])
    response = desk.client.get(public_url)
    assert response.status_code == 200 and response.context["publication"] == old
    assert response.context["source_changes"] == ["newark-meeting-42"]


def test_public_payload_contains_only_sanitized_snapshot_and_private_note_never_leaks(
    desk,
):
    location = _reviewable(desk)
    _login(desk, "draft_reviewer")
    secret = "PRIVATE REVIEW NOTE <script>not public</script>"
    assert (
        _decision(
            desk, location, "approve", 2, sources_checked="yes", review_note=secret
        ).status_code
        == 303
    )
    _login(desk)
    assert _decision(desk, location, "publish", 3, ack_public="yes").status_code == 303
    draft = _draft(desk, location)
    public_url = "/briefings/published/" + draft["workflow"]["public_id"]
    desk.client.cookies.clear()
    detail = desk.client.get(public_url)
    listing = desk.client.get("/briefings/published")
    assert detail.status_code == 200 and listing.status_code == 200
    publication = detail.context["publication"]
    assert set(publication) == {
        "id",
        "title",
        "body",
        "method",
        "model",
        "sources",
        "citation_ids",
        "revision",
        "published_at",
    }
    for response in (detail, listing):
        for private in (
            secret,
            draft["id"],
            "draft_owner",
            "draft_reviewer",
            *(user["id"] for user in desk.users.values()),
        ):
            assert private not in response.text
    assert "owner_id" not in str(publication) and "review_note" not in str(publication)
    assert desk.client.get(location, follow_redirects=False).status_code == 303


def test_other_admin_and_anonymous_users_have_no_review_or_publish_authority(desk):
    location = _reviewable(desk)
    database.set_role(desk.settings, "other_member", "admin")
    _login(desk, "other_member")
    for action in ("submit", "approve", "request_changes", "publish", "withdraw"):
        assert _decision(desk, location, action, 2).status_code == 404
    desk.client.cookies.clear()
    assert _decision(desk, location, "approve", 2).status_code == 401
    assert desk.client.get("/briefings/published").context["publications"] == []


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"csrf_token": "wrong"}, 403),
        ({"review_note": "x" * 2001}, 422),
        ({"action": "admin_approve"}, 422),
        ({"revision": "0"}, 422),
        ({"owner_id": "forged"}, 422),
        ({"sources_checked": "no"}, 422),
    ],
)
def test_workflow_input_and_csrf_guards_never_mutate(desk, changes, status):
    location = _reviewable(desk)
    before = _draft(desk, location)
    assert _decision(desk, location, "submit", 2, **changes).status_code == status
    assert _draft(desk, location) == before


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
def test_publish_holds_corpus_write_reservation_through_snapshot_commit(
    desk, monkeypatch, journal
):
    location = _approved(desk)
    with sqlite3.connect(desk.corpus) as connection:
        assert (
            connection.execute("PRAGMA journal_mode=" + journal).fetchone()[0].upper()
            == journal
        )
    original = civic_briefing_workflow._public_snapshot
    attempted = []

    def outside_writer():
        with sqlite3.connect(desk.corpus, timeout=0.05) as connection:
            connection.execute(
                "UPDATE civic_sources SET content_hash=? WHERE source_id=?",
                ("changed", "newark-meeting-42"),
            )

    def interleave(*args):
        with ThreadPoolExecutor(max_workers=1) as pool:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                pool.submit(outside_writer).result(timeout=2)
        attempted.append(True)
        return original(*args)

    monkeypatch.setattr(civic_briefing_workflow, "_public_snapshot", interleave)
    assert _decision(desk, location, "publish", 3, ack_public="yes").status_code == 303
    assert attempted == [True]
    assert desk.client.get(location).context["source_changes"] == []


def test_workflow_stream_and_duplicate_fields_are_bounded_before_decision(desk):
    location = _reviewable(desk)
    original = _draft(desk, location)
    pairs = [
        ("csrf_token", _csrf(desk.client)),
        ("action", "submit"),
        ("revision", "2"),
        ("revision", "1"),
    ]
    assert (
        desk.client.post(
            location + "/workflow",
            content=urlencode(pairs),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ).status_code
        == 422
    )
    assert (
        desk.client.post(
            location + "/workflow",
            content=b"x" * 160_001,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ).status_code
        == 413
    )
    assert _draft(desk, location) == original


def test_owner_published_html_is_escaped_for_anonymous_visitors(desk):
    _login(desk)
    response, _ = _create(desk, reviewer="draft_reviewer")
    location = response.headers["location"]
    title = "<script>alert(1)</script>"
    body = "<img src=x onerror=alert(2)>"
    assert (
        _edit(
            desk, location, title=title, body=body, reviewer_username="draft_reviewer"
        ).status_code
        == 303
    )
    assert _decision(desk, location, "submit", 2).status_code == 303
    _login(desk, "draft_reviewer")
    assert (
        _decision(desk, location, "approve", 3, sources_checked="yes").status_code
        == 303
    )
    _login(desk)
    assert _decision(desk, location, "publish", 4, ack_public="yes").status_code == 303
    public_id = _draft(desk, location)["workflow"]["public_id"]
    desk.client.cookies.clear()
    page = desk.client.get("/briefings/published/" + public_id)
    assert page.status_code == 200
    assert title not in page.text and body not in page.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text
    assert "&lt;img src=x onerror=alert(2)&gt;" in page.text


def test_stale_in_review_evidence_allows_request_changes_but_not_approval(desk):
    location = _reviewable(desk)
    changed = deepcopy(desk.documents[0])
    changed["text"] = "The updated source now lists the Annex."
    civic_store.upsert_documents(desk.corpus, [changed])
    _login(desk, "draft_reviewer")
    page = desk.client.get(location)
    assert page.context["source_changes"] == ["newark-meeting-42"]
    assert page.context["workflow_permissions"]["can_review"] is True
    buttons = re.findall(r"<button\b[^>]*>", page.text)
    approve = next(tag for tag in buttons if 'value="approve"' in tag)
    request_changes = next(tag for tag in buttons if 'value="request_changes"' in tag)
    assert "disabled" in approve and "disabled" not in request_changes
    assert (
        _decision(desk, location, "approve", 2, sources_checked="yes").status_code
        == 409
    )
    assert _draft(desk, location)["workflow"]["state"] == "in_review"
    assert (
        _decision(
            desk,
            location,
            "request_changes",
            2,
            review_note="Please replace the superseded evidence before review.",
        ).status_code
        == 303
    )
    current = _draft(desk, location)
    assert current["workflow"]["state"] == "changes_requested"
    assert current["revision"] == 3
    assert current["workflow"]["approved_revision"] is None
