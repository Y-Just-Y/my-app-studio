"""Private briefing workflows use isolated accounts/corpus and mocked AI only."""

from copy import deepcopy
import hashlib
import os
import sqlite3
from types import SimpleNamespace
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app import civic_ai, civic_briefings, civic_limits, civic_store, civic_usage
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
