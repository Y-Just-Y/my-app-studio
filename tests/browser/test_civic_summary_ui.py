"""Real Chromium with mocked summary replies, isolated templates and no paid calls."""

from copy import deepcopy
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import UUID

from fastapi.testclient import TestClient
from playwright.sync_api import expect
import pytest

from app import civic_ai, civic_store, security
from app.features import briefings
from app.main import create_app

pytestmark = pytest.mark.e2e
PASSPHRASE = "disposable summary browser fixture passphrase"
AVAILABLE = {
    "state": "available",
    "remaining_requests": 5,
    "remaining_tokens": 20000,
    "reset_at": "2026-12-02T00:00:00+00:00",
    "retry_after_seconds": None,
}


@pytest.fixture(name="summary_ui")
def fixture_summary_ui(settings, monkeypatch):
    """Render the real page/assets; the browser intercepts only summary execution."""
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("CIVIC_AI_ENABLED", "0")
    monkeypatch.setenv("STUDIO_LIVE_RELOAD", "0")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Summary UI tests must never call a model or embedding.")

    monkeypatch.setattr(civic_ai, "_request", forbidden)
    monkeypatch.setattr(civic_ai, "embed_texts", forbidden)
    monkeypatch.setattr(briefings, "_ai_enabled", lambda _request: True)
    access = deepcopy(AVAILABLE)
    original_render = briefings.render

    def render(request, template, context, **kwargs):
        return original_render(
            request, template, {**context, "ai_access": access}, **kwargs
        )

    monkeypatch.setattr(briefings, "render", render)
    application = create_app(settings)
    security.signup(settings, "summary_reader", PASSPHRASE)
    documents = [
        {
            "source_id": f"newark-meeting-{identity}",
            "title": f"Synthetic council meeting {identity}",
            "url": f"https://webapi.legistar.com/v1/newark/events/{identity}",
            "heading": "Synthetic source fixture",
            "text": "This invented fixture lists a scheduled Council Chamber meeting.",
            "metadata": {
                "kind": "meeting",
                "event_id": identity,
                "meeting_date": "2026-11-24",
                "meeting_time": "6:30 PM",
                "timezone": "America/New_York",
                "location": "Council Chamber",
            },
            "fetched_at": "2026-12-01T04:00:00+00:00",
        }
        for identity in (101, 102)
    ]
    civic_store.upsert_documents(application.state.civic_database, documents)
    with TestClient(application, base_url=settings.origin) as client:
        yield SimpleNamespace(
            client=client,
            origin=settings.origin,
            access=access,
            documents=documents,
        )


def _login(fixture):
    token = fixture.client.get("/api/csrf").json()["csrf_token"]
    response = fixture.client.post(
        "/api/login",
        json={"username": "summary_reader", "password": PASSPHRASE},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200


def _attach(page, fixture, summary_handler):
    def handler(route):
        request = route.request
        address = urlsplit(request.url)
        assert request.url.startswith(fixture.origin + "/")
        if address.path.endswith("/summary"):
            assert request.method == "POST"
            assert request.headers.get("x-csrf-token")
            summary_handler(route)
            return
        assert request.method == "GET", "A preview must not save or share a draft."
        response = fixture.client.get(address.path)
        route.fulfill(
            status=response.status_code,
            body=response.content,
            headers={
                key: response.headers[key]
                for key in ("content-type", "content-security-policy")
                if key in response.headers
            },
        )

    page.route("**/*", handler)
    page.goto(fixture.origin + "/briefings")


def _result(meeting_id):
    return {
        "answer": "Synthetic preview <img src=x onerror=alert(1)>: "
        "the saved fixture lists Council Chamber.",
        "sources": [
            {
                "chunk_id": meeting_id + "-v1-001",
                "title": "Synthetic source <script>bad()</script>",
                "text": "Selected evidence <img src=x> is displayed as text.",
                "url": "https://webapi.legistar.com/v1/newark/events/101",
                "version": 1,
                "fetched_at": "2026-12-01T04:00:00+00:00",
                "source_updated_at": None,
            },
            {
                "chunk_id": "newark-agenda-1001-v1-001",
                "title": "Unsafe link fixture",
                "text": "A selected linked agenda fixture, not proof of a vote.",
                "url": "javascript:alert(1)",
                "version": 1,
                "fetched_at": "2026-12-01T04:00:00+00:00",
                "source_updated_at": None,
            },
        ],
        "citation_ids": [meeting_id + "-v1-001", "newark-agenda-1001-v1-001"],
        "insufficient_evidence": False,
        "model": "mocked-summary-provider",
        "checked_at": "2026-12-01T04:05:00+00:00",
        "usage": {**AVAILABLE, "remaining_requests": 4},
    }


def test_summary_load_access_states_never_start_paid_requests(page, summary_ui):
    """Anonymous/limited/missing state stays disabled with a real rendered page."""
    calls = []
    _attach(page, summary_ui, calls.append)
    expect(
        page.get_by_role("link", name="Log in to summarize this meeting")
    ).to_have_count(2)
    expect(page.locator("[data-meeting-summary]")).to_have_count(0)
    assert not calls
    _login(summary_ui)
    summary_ui.access["state"] = "limited"
    page.reload()
    expect(page.locator("[data-meeting-summary]")).to_have_count(2)
    assert all(
        page.locator("[data-meeting-summary]").nth(index).is_disabled()
        for index in range(2)
    )
    expect(page.locator("[data-summary-access]")).to_contain_text(
        "allowance is used up"
    )
    summary_ui.access["state"] = "unknown-state"
    page.reload()
    assert page.locator("[data-meeting-summary]").first.is_disabled()
    assert not calls
    assert (
        "connect-src 'self'"
        in summary_ui.client.get("/briefings").headers["content-security-policy"]
    )


def test_summary_is_one_explicit_preview_with_inert_citations_and_manual_handoff(
    page, summary_ui
):
    """One held request disables both cards; returned HTML remains inert text."""
    _login(summary_ui)
    pending, bodies = [], []

    def summary(route):
        pending.append(route)
        bodies.append(route.request.post_data_json)

    _attach(page, summary_ui, summary)
    assert not bodies
    button = page.locator("[data-meeting-summary]").first
    meeting_id = button.get_attribute("data-meeting-id")
    button.focus()
    page.keyboard.press("Enter")
    expect(button).to_be_disabled()
    expect(page.locator("[data-meeting-summary]").nth(1)).to_be_disabled()
    assert len(bodies) == 1
    assert set(bodies[0]) == {"request_token"}
    assert UUID(bodies[0]["request_token"]).version == 4
    pending[0].fulfill(status=200, json=_result(meeting_id))
    region = page.locator("[data-summary-result]").first
    expect(region).to_be_visible()
    expect(region).to_be_focused()
    expect(region).to_contain_text("<img src=x onerror=alert(1)>")
    expect(region).to_contain_text("does not establish meeting occurrence")
    expect(region.locator("img, script, iframe")).to_have_count(0)
    expect(
        region.get_by_text("Not saved, shared or published.", exact=False)
    ).to_be_visible()
    region.locator("summary").click()
    expect(region).to_contain_text("Source version 1")
    expect(region).to_contain_text("America/New_York")
    expect(region.locator('a[href^="javascript:"]')).to_have_count(0)
    expect(region.locator('a[href^="/sources/records/"]')).to_have_count(1)
    expect(button).to_have_text("Summary shown")
    assert button.is_disabled()
    assert page.locator("[data-meeting-summary]").nth(1).is_enabled()
    region.get_by_role("link", name="Use this meeting in Create briefing").click()
    expect(page.get_by_label("Meeting", exact=True)).to_have_value(meeting_id)
    expect(page.get_by_label("Draft method", exact=True)).to_have_value("source")
    assert len(bodies) == 1
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate(
            "document.documentElement.scrollWidth <= window.innerWidth"
        )
        assert (
            button.evaluate("element => element.getBoundingClientRect().height") >= 44
        )


def test_transport_retry_reuses_uuid_and_limit_response_stops_more_requests(
    page, summary_ui
):
    """A dropped response never launches an automatic retry or new nonce."""
    _login(summary_ui)
    bodies = []

    def summary(route):
        bodies.append(route.request.post_data_json)
        if len(bodies) == 1:
            route.abort("failed")
        else:
            route.fulfill(
                status=429,
                json={
                    "detail": "The controlled allowance is exhausted.",
                    "usage": {**AVAILABLE, "state": "limited", "remaining_requests": 0},
                },
            )

    _attach(page, summary_ui, summary)
    button = page.locator("[data-meeting-summary]").first
    button.click()
    expect(button).to_have_text("Retry same request")
    expect(page.locator("[data-summary-status]").first).to_contain_text(
        "No automatic retry"
    )
    assert len(bodies) == 1
    button.click()
    expect(page.locator("[data-summary-status]").first).to_contain_text(
        "controlled allowance"
    )
    assert bodies[0] == bodies[1]
    assert len(bodies) == 2
    expect(button).to_be_disabled()
    expect(page.locator("[data-meeting-summary]").nth(1)).to_be_disabled()
    expect(page.locator("[data-summary-access]")).to_contain_text(
        "0 AI requests remaining"
    )
    expect(page.locator("[data-summary-result]").first).to_be_hidden()
