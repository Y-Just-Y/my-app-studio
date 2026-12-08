"""Production chat UI with controlled browser responses; no model or provider calls."""

import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
import uuid

from jinja2 import Environment, FileSystemLoader, select_autoescape
import pytest
from playwright.sync_api import expect

from app import assets, branding, civic_sources

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://civic-ui.test"
pytestmark = pytest.mark.e2e
POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self'; connect-src 'self'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)


def _allowance(state="available", requests=3, tokens=12000):
    return {
        "state": state,
        "remaining_requests": requests,
        "remaining_tokens": tokens,
        "reset_at": "2026-12-02T00:00:00+00:00",
        "retry_after_seconds": None,
    }


def _answer(mode="source_search", usage=None):
    return {
        "answer": "Controlled UI fixture: see the dated source evidence.",
        "mode": mode,
        "model": "fixture-model" if mode == "ai" else None,
        "insufficient_evidence": False,
        "citation_ids": ["fixture-census-2025"],
        "checked_at": "2026-12-01T06:00:00+00:00",
        "usage": usage or _allowance(),
        "sources": [
            {
                "chunk_id": "fixture-census-2025",
                "title": "Controlled Census fixture",
                "url": "https://api.census.gov/data/2025/acs/acs1/subject",
                "text": "This fixture tests source periods, not real Census accuracy.",
                "kind": "census",
                "period_label": "2025 ACS 1-year estimates",
                "as_of": "2025",
                "fetched_at": "2026-12-01T05:00:00+00:00",
                "source_updated_at": None,
                "freshness": "stale",
            }
        ],
    }


def _html(signed_in, allowance, path="/ask", source_reader=None, conversation=None):
    """Render the real template with explicitly synthetic public context."""
    environment = Environment(
        loader=FileSystemLoader(ROOT / "app" / "templates"),
        autoescape=select_autoescape(["html"]),
    )
    environment.globals["civic_conversation_state"] = lambda _request: conversation
    environment.globals["asset_url"] = assets.asset_url
    environment.globals["civic_appearance"] = lambda _settings, _user: "auto"
    environment.globals["source_page_url"] = civic_sources.source_page_url
    environment.globals["civic_widget_allowance"] = lambda _request, _user: allowance
    state = SimpleNamespace(
        brand=branding.load_brand,
        feature_flags=lambda: {"accounts": True, "roles": True},
        current_user=lambda _request: (
            {"username": "ui-fixture", "role": "member"} if signed_in else None
        ),
        live_reload=False,
    )
    civic = {
        "provider": {"enabled": True},
        "budget": {"available": False},
        "sources": 0,
        "chunks": 0,
        "last_fetched_at": None,
        "coverage": "Controlled UI fixture records only.",
        "vectors": {"complete": False, "indexed_chunks": 0, "total_chunks": 0},
        "refresh": {
            "schedule": {"configured": True},
            "message": "Controlled nightly check fixture.",
            "completed_at": None,
            "sources": {
                "council": {"status": "ok"},
                "budget_2026_introduced": {"status": "unavailable"},
            },
        },
        "documents": [],
    }
    live = {
        "schedule_configured": True,
        "sources": {
            identifier: {
                "check_interval": interval,
                "fetched_at": "2026-12-01T05:00:00+00:00",
                "status": "ok",
            }
            for identifier, interval in (
                ("council", "Every hour"),
                ("weather", "Every 15 minutes"),
                ("census", "Every day"),
                ("treasury", "Every hour"),
                ("world_debt", "Every week"),
            )
        },
    }
    template = (
        environment.get_template("civic_chat.html")
        if path == "/ask"
        else environment.from_string(
            '{% extends "base.html" %}{% block content %}'
            '<h1>Controlled Civic fixture</h1><a href="#fixture-end">Page link</a>'
            '<p id="fixture-end">Synthetic page content.</p>{% endblock %}'
        )
    )
    return template.render(
        request=SimpleNamespace(
            app=SimpleNamespace(state=state), url=SimpleNamespace(path=path)
        ),
        civic=civic,
        live=live,
        ai_access=allowance,
        source_reader=source_reader,
    )


def _mount(page, *, signed_in=True, allowance=None, path="/ask", source_reader=None):
    """Only the actual DOM/assets run; every HTTP response is an isolated fixture."""
    allowance = allowance or _allowance()
    network = SimpleNamespace(
        posts=[],
        held=[],
        conversation={"turns": [], "draft": "", "mode": "search", "meeting": None},
        allowance_checks=0,
        allowance=allowance,
        handler=None,
        external=[],
        errors=[],
        csp=[],
    )
    static_files = {
        "site.css",
        "civic-chat.css",
        "civic-shell.css",
        "civic-dark.css",
        "civic-chat-page.css",
        "civic-widget.css",
        "civic-widget.js",
        "civic-sources.js",
        "civic.js",
        "logo.svg",
    }

    def route_request(route):
        parsed = urlsplit(route.request.url)
        if not route.request.url.startswith(ORIGIN + "/"):
            network.external.append(route.request.url)
            route.abort()
        elif parsed.path in {path, "/ask"}:
            markup = _html(
                signed_in,
                allowance,
                parsed.path,
                source_reader if parsed.path == path else None,
                network.conversation,
            )
            route.fulfill(
                content_type="text/html",
                body=markup,
                headers={"Content-Security-Policy": POLICY},
            )
        elif parsed.path == "/brand.css":
            route.fulfill(content_type="text/css", body=branding.stylesheet())
        elif parsed.path.startswith("/static/") and parsed.path[8:] in static_files:
            filename = parsed.path[8:]
            content_type = (
                "application/javascript"
                if filename.endswith(".js")
                else "text/css" if filename.endswith(".css") else "image/svg+xml"
            )
            route.fulfill(
                content_type=content_type,
                body=(ROOT / "app" / "static" / filename).read_bytes(),
            )
        elif parsed.path == "/api/csrf":
            route.fulfill(json={"csrf_token": "controlled-ui-csrf-token"})
        elif parsed.path == "/api/civic/conversation/draft":
            network.conversation.update(json.loads(route.request.post_data))
            route.fulfill(json={"saved": True})
        elif parsed.path == "/api/civic/conversation/clear":
            network.conversation.update(turns=[], draft="", mode="search", meeting=None)
            route.fulfill(json={"cleared": True})
        elif parsed.path == "/api/civic/allowance":
            network.allowance_checks += 1
            route.fulfill(json=network.allowance, headers={"Cache-Control": "no-store"})
        elif parsed.path == "/api/civic/chat":
            payload = json.loads(route.request.post_data)
            network.posts.append(payload)
            if network.handler:
                network.handler(route, payload)
            else:
                network.held.append(route)
        else:
            route.abort()
            pytest.fail("Unexpected controlled UI request: " + parsed.path)

    page.on("pageerror", lambda error: network.errors.append(str(error)))
    page.on(
        "console",
        lambda entry: (
            network.csp.append(entry.text)
            if "Content Security Policy" in entry.text
            else None
        ),
    )
    page.route("**/*", route_request)
    page.goto(ORIGIN + path)
    heading = "Ask Newark." if path == "/ask" else "Controlled Civic fixture"
    expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()
    return network


def _finish(route, result=None, *, status=200):
    route.fulfill(status=status, json=result or _answer())


def _assert_clean(network):
    assert not network.external
    assert not network.errors
    assert not network.csp


def _meeting(identifier="newark-meeting-71", version=3, title="Controlled meeting"):
    """Synthetic context tests selection behavior, not real meeting accuracy."""
    return {
        "source_id": identifier,
        "version": version,
        "title": title,
        "profile_url": "/meetings/" + identifier,
    }


def _meeting_answer(context):
    result = _answer()
    result["meeting_context"] = context
    return result


def _open_chat(page, path):
    if path != "/ask":
        page.get_by_role("button", name="Open Ask Newark", exact=True).click()
        expect(page.locator("[data-widget-dialog]")).to_be_visible()


@pytest.mark.parametrize("path", ["/ask", "/"])
def test_free_meeting_followups_update_and_restore_the_conversation(page, path):
    """Both chat views carry selected evidence, then release it for unrelated facts."""
    network = _mount(page, path=path)
    _open_chat(page, path)
    question = page.get_by_label("What would you like to know?")
    context = page.locator("[data-meeting-context]")
    link = page.locator("[data-meeting-context-link]")
    selected = _meeting()
    reply = _meeting_answer(selected)
    reply["answer_details"] = "A saved passage.\nLiteral <em>record label</em>."
    network.handler = lambda route, _payload: _finish(route, reply)
    expect(page.get_by_role("button", name="Latest meeting summary")).to_have_count(0)
    question.fill("What happened in the latest council meeting?")
    assert network.posts == []
    question.press("Enter")
    expect(context).to_be_visible()
    expect(link).to_have_text(selected["title"])
    expect(link).to_have_attribute("href", selected["profile_url"])
    assert network.posts[0] == {
        "question": "What happened in the latest council meeting?",
        "mode": "search",
    }

    # Both views lead with the answer. Citations and longer excerpts open on demand.
    answer = page.locator(".chat-message.assistant").last
    expect(answer.locator(".message-text")).to_have_text(reply["answer"])
    expect(answer.get_by_text("Saved excerpts", exact=True)).to_be_hidden()
    answer.get_by_role("button", name="Click to show evidence").click()
    expect(answer.get_by_role("link", name="Controlled Census fixture")).to_be_visible()
    expect(answer.locator(".citation-list .source-excerpt")).to_have_count(0)
    expect(answer.get_by_text("Show 1 more source", exact=True)).to_have_count(0)
    saved = answer.locator(".answer-details summary")
    excerpt = answer.locator(".answer-details p")
    expect(saved).to_have_text("Saved excerpts")
    expect(excerpt).to_be_hidden()
    saved.focus()
    page.keyboard.press("Enter")
    expect(excerpt).to_be_visible()
    expect(excerpt).to_contain_text("Literal <em>record label</em>.")
    expect(excerpt.locator("em")).to_have_count(0)
    page.keyboard.press("Space")
    expect(excerpt).to_be_hidden()
    assert len(network.posts) == 1

    network.handler = lambda route, _payload: _finish(route, _meeting_answer(selected))
    question.fill("What about housing?")
    question.press("Enter")
    expect(page.locator(".message-mode")).to_have_count(2)
    assert network.posts[1] == {
        "question": "What about housing?",
        "mode": "search",
        "context_source_id": selected["source_id"],
        "context_source_version": selected["version"],
    }

    # The server chooses a newly named date; the next short question uses it.
    selected = _meeting("newark-meeting-72", 5, "Another controlled meeting")
    question.fill("What about the November 5 council meeting?")
    question.press("Enter")
    expect(link).to_have_text(selected["title"])
    question.fill("What about transportation?")
    question.press("Enter")
    expect(page.locator(".message-mode")).to_have_count(4)
    assert network.posts[3]["context_source_id"] == "newark-meeting-72"
    assert network.posts[3]["context_source_version"] == 5

    def record_fact(route, payload):
        reply = _answer()
        network.conversation["turns"].append(
            {
                "id": uuid.uuid4().hex,
                "mode": payload["mode"],
                "question": payload["question"],
                "result": reply,
            }
        )
        network.conversation["meeting"] = None
        _finish(route, reply)

    network.handler = record_fact
    question.fill("What is the saved Newark weather forecast?")
    question.press("Enter")
    expect(context).to_be_hidden()
    expect(question).to_have_value("")
    question.fill("What is Newark's population estimate?")
    question.press("Enter")
    expect(page.locator(".message-mode")).to_have_count(6)
    assert network.posts[-1] == {
        "question": "What is Newark's population estimate?",
        "mode": "search",
    }
    assert network.allowance_checks == 0
    assert page.evaluate("localStorage.length === 0 && sessionStorage.length === 0")
    page.reload()
    _open_chat(page, path)
    expect(context).to_be_hidden()
    expect(page.locator(".chat-message.reader").last).to_contain_text(
        "Newark's population estimate"
    )
    expect(page.locator(".chat-message.assistant").last).to_contain_text(
        "Controlled Census fixture"
    )
    _assert_clean(network)


@pytest.mark.parametrize("citation_exact", [True, False])
def test_source_widget_seeds_only_an_exact_current_meeting(page, citation_exact):
    """A historical citation gap cannot silently supply current meeting context."""
    title = '<img src=x onerror="window.uiInjected=true"> controlled meeting'
    path = "/sources/records/newark-meeting-71"
    network = _mount(
        page,
        path=path,
        source_reader={
            "meeting": {"date": "2026-12-02"},
            "citation_exact": citation_exact,
            "source_id": "newark-meeting-71",
            "current_version": 2147483647,
            "title": title,
        },
    )
    _open_chat(page, path)
    context = page.locator("[data-meeting-context]")
    if citation_exact:
        expect(context).to_be_visible()
        expect(page.locator("[data-meeting-context-link]")).to_have_text(title)
    else:
        expect(context).to_be_hidden()
        expect(page.locator("[data-meeting-seed]")).to_have_count(0)
    assert page.locator(".meeting-context img, .meeting-context script").count() == 0
    assert page.evaluate("window.uiInjected === undefined")
    network.handler = lambda route, _payload: _finish(route, _meeting_answer(None))
    question = page.get_by_label("What would you like to know?")
    question.fill("What about housing?")
    question.press("Enter")
    expect(page.locator(".message-mode")).to_have_count(1)
    expected = {"question": "What about housing?", "mode": "search"}
    if citation_exact:
        expected.update(
            context_source_id="newark-meeting-71",
            context_source_version=2147483647,
        )
    assert network.posts == [expected]
    expect(context).to_be_hidden()
    _assert_clean(network)


def test_clear_meeting_is_keyboard_accessible_and_locked_during_request(page):
    """A failed request retains the chosen meeting; an explicit Clear releases it."""
    network = _mount(page)
    selected = _meeting(title="<script>window.uiInjected=true</script> meeting")
    network.handler = lambda route, _payload: _finish(route, _meeting_answer(selected))
    question = page.get_by_label("What would you like to know?")
    question.fill("Find the latest imported meeting")
    question.press("Enter")
    context = page.locator("[data-meeting-context]")
    clear = page.get_by_role("button", name="Clear saved meeting", exact=True)
    expect(context).to_be_visible()
    expect(page.locator("[data-meeting-context-link]")).to_have_text(selected["title"])
    assert page.locator(".meeting-context script").count() == 0
    network.handler = None
    question.fill("What about housing?")
    with page.expect_request(ORIGIN + "/api/civic/chat"):
        question.press("Enter")
    expect(clear).to_be_disabled()
    expect(page.get_by_label("Answer mode", exact=True)).to_be_disabled()
    page.locator("[data-question-form]").evaluate(
        "form => form.dispatchEvent(new Event('submit', {cancelable: true}))"
    )
    assert len(network.posts) == 2
    _finish(network.held.pop(), {"detail": "Controlled request failed."}, status=503)
    expect(clear).to_be_enabled()
    expect(context).to_be_visible()
    expect(question).to_have_value("What about housing?")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_label("Answer mode", exact=True).focus()
    page.keyboard.press("Tab")
    expect(page.locator("[data-meeting-context-link]")).to_be_focused()
    page.keyboard.press("Tab")
    expect(clear).to_be_focused()
    assert clear.evaluate("node => getComputedStyle(node).outlineStyle") != "none"
    page.keyboard.press("Enter")
    expect(context).to_be_hidden()
    expect(question).to_be_focused()
    expect(question).to_have_value("What about housing?")
    assert len(network.posts) == 2
    network.handler = lambda route, _payload: _finish(route)
    question.press("Enter")
    expect(page.locator(".message-mode")).to_have_count(2)
    assert network.posts[-1] == {"question": "What about housing?", "mode": "search"}
    _assert_clean(network)


@pytest.mark.parametrize(
    "invalid_fields",
    [
        {"source_id": "newark-meeting-071"},
        {"source_id": "newark-meeting-1/../../private"},
        {"version": True},
        {"version": "3"},
        {"version": 2147483648},
        {"profile_url": "javascript:window.uiInjected=true"},
        {"profile_url": "https://other.test/meetings/newark-meeting-71"},
        {"profile_url": ORIGIN + "/meetings/newark-meeting-71?private=1"},
    ],
)
def test_invalid_response_meeting_context_clears_prior_selection(page, invalid_fields):
    """Untrusted meeting metadata never becomes a link or a future request field."""
    network = _mount(page)
    result = _meeting_answer(_meeting())
    network.handler = lambda route, _payload: _finish(route, result)
    question = page.get_by_label("What would you like to know?")
    question.fill("Find a council meeting")
    question.press("Enter")
    expect(page.locator("[data-meeting-context]")).to_be_visible()
    result = _meeting_answer({**_meeting(), **invalid_fields})
    question.fill("What about housing?")
    question.press("Enter")
    expect(page.locator("[data-meeting-context]")).to_be_hidden()
    expect(page.locator("[data-meeting-context-link]")).not_to_have_attribute("href")
    question.fill("What about transportation?")
    question.press("Enter")
    expect(page.locator(".message-mode")).to_have_count(3)
    assert network.posts[-1] == {
        "question": "What about transportation?",
        "mode": "search",
    }
    assert page.evaluate("window.uiInjected === undefined")
    _assert_clean(network)


def test_paid_context_and_same_nonce_retry_bind_the_selected_source_version(page):
    """Both modes show their meeting; changing it cannot reuse a paid nonce."""
    network = _mount(page)
    network.handler = lambda route, _payload: _finish(
        route, _meeting_answer(_meeting())
    )
    question = page.get_by_label("What would you like to know?")
    mode = page.get_by_label("Answer mode", exact=True)
    context = page.locator("[data-meeting-context]")
    question.fill("Find the latest imported meeting")
    question.press("Enter")
    expect(context).to_be_visible()
    mode.select_option("ai")
    expect(context).to_be_visible()
    network.handler = lambda route, _payload: route.abort("failed")
    question.fill("Give a supported Newark meeting answer")
    page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(page.get_by_role("button", name="Retry this AI request")).to_be_enabled()
    expect(page.locator("[data-chat-pending]")).to_have_count(0)
    first = network.posts[-1]
    assert first["context_source_id"] == "newark-meeting-71"
    assert first["context_source_version"] == 3
    page.get_by_role("button", name="Retry this AI request", exact=True).click()
    expect(page.locator(".chat-error")).to_have_count(2)
    assert network.posts[-1] == first
    assert page.locator(".chat-message.reader").count() == 2  # Selection + one AI turn.
    page.get_by_role("button", name="Clear saved meeting", exact=True).click()
    expect(context).to_be_hidden()
    expect(page.get_by_role("button", name="Generate AI answer")).to_be_enabled()
    result = _answer("ai")
    result["meeting_context"] = _meeting("newark-meeting-72", 5, "A new selection")
    network.handler = lambda route, _payload: _finish(route, result)
    page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(page.locator(".message-mode").last).to_contain_text("AI-generated")
    assert set(network.posts[-1]) == {"question", "mode", "request_token"}
    assert network.posts[-1]["request_token"] != first["request_token"]
    expect(context).to_contain_text("A new selection")
    mode.select_option("search")
    expect(context).to_be_visible()
    assert network.allowance_checks == 0
    assert page.evaluate("localStorage.length === 0 && sessionStorage.length === 0")
    _assert_clean(network)


@pytest.mark.parametrize("mode_value", ["search", "ai"])
def test_widget_full_view_preserves_turns_draft_mode_and_meeting(page, mode_value):
    """A normal page navigation restores completed turns and the unfinished draft."""
    network = _mount(page, path="/")
    _open_chat(page, "/")

    def record_turn(route, payload):
        reply = dict(_meeting_answer(_meeting()), turn_id="2" * 32)
        network.conversation["turns"].append(
            {
                "id": reply["turn_id"],
                "mode": payload["mode"],
                "question": payload["question"],
                "result": reply,
            }
        )
        _finish(route, reply)

    network.handler = record_turn
    question = page.get_by_label("What would you like to know?")
    question.fill("Find the latest council meeting")
    question.press("Enter")
    expect(page.locator(".message-mode")).to_have_count(1)
    page.get_by_role("button", name="Click to show evidence").click()
    question.fill("Keep my unsent follow-up exactly here")
    mode = page.get_by_label("Answer mode", exact=True)
    mode.select_option(mode_value)
    page.get_by_role("link", name="Full view", exact=True).click()
    expect(page).to_have_url(ORIGIN + "/ask")
    expect(page.get_by_role("heading", name="Ask Newark.", exact=True)).to_be_visible()
    expect(question).to_have_value("Keep my unsent follow-up exactly here")
    expect(mode).to_have_value(mode_value)
    expect(page.locator(".chat-message.reader")).to_have_count(1)
    expect(page.locator(".message-mode")).to_have_count(1)
    expect(page.locator("[data-meeting-context-link]")).to_have_text(
        "Controlled meeting"
    )
    expect(page.locator(".evidence-panel")).to_be_visible()
    expect(page.locator(".citation-list a").first).to_be_hidden()
    page.get_by_role("button", name="Click to show evidence").click()
    expect(page.locator(".citation-list a").first).to_be_visible()
    expect(page.locator("[data-widget-dialog]")).to_have_count(0)
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert len(network.posts) == 1 and network.allowance_checks == 0
    assert page.evaluate("localStorage.length === 0 && sessionStorage.length === 0")
    _assert_clean(network)


@pytest.mark.parametrize("mode_value", ["search", "ai"])
def test_pending_dots_survive_view_changes_without_repeating_request(page, mode_value):
    """Real CSS motion reflects one pending operation, with a reduced-motion path."""
    network = _mount(page, path="/")
    _open_chat(page, "/")
    question = page.get_by_label("What would you like to know?")
    page.get_by_label("Answer mode", exact=True).select_option(mode_value)
    question.fill("Can you summarize the latest council meeting?")
    with page.expect_request(ORIGIN + "/api/civic/chat"):
        question.press("Enter")
    pending = page.locator("[data-chat-pending]")
    expect(pending).to_be_visible()
    expect(page.locator("[data-chat-status]")).to_have_text(
        "Generating an answer…" if mode_value == "ai" else "Searching saved records…"
    )
    expect(pending).to_have_attribute("aria-hidden", "true")
    expect(pending.locator(".typing-dots span")).to_have_count(3)
    dot = pending.locator(".typing-dots span").first
    expect(dot).to_have_css("animation-name", "civic-typing")
    initial = dot.evaluate("node => getComputedStyle(node).transform")
    page.wait_for_function(
        "initial => getComputedStyle(document.querySelector('.typing-dots span'))"
        ".transform !== initial",
        arg=initial,
    )
    page.emulate_media(reduced_motion="reduce")
    expect(dot).to_have_css("animation-name", "none")
    question.fill("This next draft must survive the pending reply")
    page.get_by_role("link", name="Full view", exact=True).click()
    expect(page).to_have_url(ORIGIN + "/")
    expect(pending).to_have_count(1)
    assert len(network.posts) == 1
    if mode_value == "ai":
        assert str(uuid.UUID(network.posts[0]["request_token"], version=4))
    reply = dict(_answer(mode_value), turn_id="3" * 32)
    network.conversation["turns"].append(
        {
            "id": reply["turn_id"],
            "mode": mode_value,
            "question": network.posts[0]["question"],
            "result": reply,
        }
    )
    _finish(network.held.pop(), reply)
    expect(page).to_have_url(ORIGIN + "/ask")
    expect(pending).to_have_count(0)
    expect(page.locator(".message-mode")).to_have_count(1)
    expect(question).to_have_value("This next draft must survive the pending reply")
    expect(page.locator("[data-question-form]")).to_have_attribute("aria-busy", "false")
    assert len(network.posts) == 1
    _assert_clean(network)


@pytest.mark.parametrize("path", ["/ask", "/"])
@pytest.mark.parametrize("mode_value", ["search", "ai"])
def test_typed_summary_followup_preserves_source_citations(page, path, mode_value):
    """Typing a follow-up keeps the previous non-meeting answer and its citation."""
    network = _mount(page, path=path)
    _open_chat(page, path)
    question = page.get_by_label("What would you like to know?")
    expect(page.locator("[data-meeting-tool]")).to_have_count(0)
    page.get_by_label("Answer mode", exact=True).select_option(mode_value)
    reply = _answer(mode_value)
    reply["answer"] = "The saved Census estimate covers 2025. It has a margin of error."
    reply["turn_id"] = "1" * 32
    network.handler = lambda route, _payload: _finish(route, reply)
    question.fill("What year does the Census estimate cover?")
    question.press("Enter")
    expect(page.locator(".message-mode")).to_have_count(1)
    followup = dict(
        reply, answer="The estimate covers 2025.", retrieval="previous_answer"
    )
    network.handler = lambda route, _payload: _finish(route, followup)
    question.fill("Can you summarize that?")
    question.press("Enter")
    expect(page.locator(".message-mode")).to_have_count(2)
    assert network.posts[-1]["question"] == "Can you summarize that?"
    assert network.posts[-1]["reply_to"] == reply["turn_id"]
    assert "context_source_id" not in network.posts[-1]
    answer = page.locator(".chat-message.assistant").last
    expect(answer.locator(".message-text")).to_have_text(followup["answer"])
    expect(answer.locator(".citation-list a").first).to_be_hidden()
    answer.get_by_role("button", name="Click to show evidence").click()
    expect(answer.get_by_role("link", name="Controlled Census fixture")).to_be_visible()
    first_answer = page.locator(".chat-message.assistant").first
    expect(first_answer.locator(".citation-list a").first).to_be_hidden()
    expect(answer.locator(".message-mode")).to_contain_text(
        "AI-generated" if mode_value == "ai" else "Summary of the previous answer"
    )
    assert len(network.posts) == 2
    _assert_clean(network)


def test_deterministic_ai_mode_reply_is_labeled_saved_evidence(page):
    """A supported deterministic answer cannot be presented as model synthesis."""
    network = _mount(page)
    result = _meeting_answer(_meeting())
    result["answer"] = "Controlled saved speaker evidence, not model generation."
    network.handler = lambda route, _payload: _finish(route, result)
    page.get_by_label("Answer mode", exact=True).select_option("ai")
    page.get_by_label("What would you like to know?").fill("Who spoke at this meeting?")
    page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(page.locator(".message-mode")).to_have_text(
        "From saved records · no AI call"
    )
    expect(page.locator("[data-meeting-context]")).to_be_visible()
    expect(page.locator("[data-chat-pending]")).to_have_count(0)
    assert len(network.posts) == 1
    _assert_clean(network)


def test_anonymous_source_search_has_dated_inert_evidence(page):
    """Anonymous browsing/search costs no AI request; response text cannot run."""
    network = _mount(
        page,
        signed_in=False,
        allowance=_allowance("login_required", requests=None, tokens=None),
    )
    expect(page.locator("[data-civic-widget]")).to_have_count(0)
    expect(page.locator("[data-civic-chat]")).to_have_count(1)
    expect(page.locator("#answer-mode")).to_have_value("search")
    expect(page.locator('#answer-mode option[value="ai"]')).to_be_disabled()
    expect(page.get_by_role("link", name="Log in for AI answers")).to_be_visible()
    expect(page.locator("[data-ai-quota]")).to_be_hidden()
    expect(page.locator(".evidence-panel")).to_contain_text("Every hour")
    expect(page.locator(".evidence-panel")).to_contain_text("Every day")
    expect(page.get_by_role("button", name="Latest imported meeting")).to_have_count(0)
    assert network.posts == []
    page.get_by_label("What would you like to know?").fill(
        "Find Newark Census source passages"
    )
    result = _answer(usage=_allowance("login_required", requests=None, tokens=None))
    result["answer"] = '<img src="x" onerror="window.uiInjected=true">'
    result["sources"][0]["text"] = "<script>window.uiInjected=true</script>"
    result["sources"].append(
        {
            "title": "<img src=x onerror=window.uiInjected=true>",
            "url": "javascript:window.uiInjected=true",
            "text": "A malformed link stays inert.",
            "metadata": {},
        }
    )
    result["sources"].append(
        {
            "title": "Controlled survey-year fixture",
            "url": "https://api.census.gov/data/2025/acs/acs1/subject",
            "text": "A source year alone is not a budget fiscal year.",
            "metadata": {"kind": "census", "year": 2025},
        }
    )
    network.handler = lambda route, _payload: _finish(route, result)
    page.get_by_role("button", name="Ask the records", exact=True).click()
    expect(page.locator(".message-mode")).to_have_text(
        "From saved records · no AI call"
    )
    assert len(network.posts) == 1
    assert network.posts[0]["mode"] == "search"
    assert "request_token" not in network.posts[0]
    expect(page.locator(".citation-list > li").first).to_be_hidden()
    expect(page.get_by_text("Show 2 more sources", exact=True)).to_be_hidden()
    page.get_by_role("button", name="Click to show evidence").press("Enter")
    expect(page.locator('#answer-mode option[value="ai"]')).to_be_disabled()
    expect(page.locator("[data-source-period]").first).to_have_text(
        "Source period: 2025 ACS 1-year estimates"
    )
    expect(page.locator("[data-source-fetched]").first).to_contain_text("Dec 1, 2026")
    expect(page.locator("[data-source-as-of]")).to_have_text("Data as of: 2025")
    expect(page.locator('[data-source-status="stale"]')).to_contain_text(
        "this source is stale"
    )
    expect(page.locator("[data-source-period]").nth(1)).to_have_text(
        "Source period: Not provided"
    )
    expect(page.locator("[data-source-fetched]").nth(1)).to_have_text(
        "Fetched: Not provided"
    )
    expect(page.locator("[data-source-period]").nth(2)).to_have_text(
        "Source period: Source year 2025"
    )
    expect(page.locator(".citation-list > li").first).to_be_visible()
    expect(page.locator(".citation-list > li").nth(1)).to_be_hidden()
    page.get_by_text("Show 2 more sources", exact=True).click()
    expect(page.locator(".citation-list > li").nth(1)).to_be_visible()
    assert page.locator(".chat-transcript img, .chat-transcript script").count() == 0
    assert page.locator('.chat-transcript a[href^="javascript:"]').count() == 0
    assert page.evaluate("window.uiInjected === undefined")
    assert network.allowance_checks == 0
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert (
        page.locator(".message-text").first.evaluate(
            "node => parseFloat(getComputedStyle(node).fontSize)"
        )
        >= 16
    )
    question = page.get_by_label("What would you like to know?")
    question.focus()
    page.keyboard.press("Tab")
    expect(page.get_by_label("Answer mode", exact=True)).to_be_focused()
    assert (
        page.get_by_label("Answer mode", exact=True).evaluate(
            "node => getComputedStyle(node).outlineStyle"
        )
        != "none"
    )
    _assert_clean(network)


def test_explicit_ai_click_guards_duplicates_and_keeps_next_draft(page):
    """One operation owns one UUID while the reader can type their next question."""
    network = _mount(page)
    question = page.get_by_label("What would you like to know?")
    page.get_by_label("Answer mode", exact=True).select_option("ai")
    question.fill("What year does Newark's population figure represent?")
    assert network.posts == []
    with page.expect_request(ORIGIN + "/api/civic/chat"):
        page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(page.locator("[data-question-form]")).to_have_attribute("aria-busy", "true")
    page.locator("[data-question-form]").evaluate("""form => {
          for (let i = 0; i < 3; i++) {
            form.dispatchEvent(new Event('submit', {bubbles: true, cancelable: true}));
          }
        }""")
    assert len(network.posts) == 1
    token = network.posts[0]["request_token"]
    assert str(uuid.UUID(token, version=4)) == token
    assert page.locator(".chat-message.reader").count() == 1
    question.fill("What does the saved forecast say for Newark?")
    _finish(network.held.pop(), _answer("ai", _allowance(requests=2, tokens=9000)))
    expect(page.locator(".message-mode")).to_contain_text("AI-generated")
    expect(question).to_have_value("What does the saved forecast say for Newark?")
    expect(page.get_by_label("Answer mode", exact=True)).to_have_value("ai")
    expect(page.locator("[data-ai-quota]")).to_contain_text("2 AI requests remaining")
    expect(page.locator("[data-ai-quota]")).to_contain_text("9,000")
    expect(page.locator("[data-ai-quota]")).to_contain_text("EST")
    expect(page.locator("[data-question-form]")).to_have_attribute("aria-busy", "false")
    assert len(network.posts) == 1
    network.handler = lambda route, _payload: _finish(
        route, _answer("ai", _allowance(requests=1, tokens=6000))
    )
    page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(question).to_have_value("")
    expect(page.locator(".message-mode")).to_have_count(2)
    assert network.posts[1]["request_token"] != token
    _assert_clean(network)


def test_lost_ai_response_reuses_nonce_then_quota_keeps_free_search(page):
    """Retry is explicit, replay makes no cached-answer promise, and zero is real."""
    network = _mount(page)
    question = page.get_by_label("What would you like to know?")
    mode = page.get_by_label("Answer mode", exact=True)
    mode.select_option("ai")
    question.fill("What was the introduced Newark budget year?")

    def lose_response(route, _payload):
        route.abort("failed")

    network.handler = lose_response
    page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(page.get_by_role("button", name="Retry this AI request")).to_be_enabled()
    assert len(network.posts) == 1
    original = network.posts[0]["request_token"]
    expect(question).to_have_value("What was the introduced Newark budget year?")
    expect(mode).to_have_value("ai")
    expect(page.locator("[data-chat-status]")).to_contain_text("No automatic retry")
    network.handler = lambda route, _payload: _finish(
        route,
        {"detail": "That request cannot be replayed.", "usage": _allowance(requests=2)},
        status=409,
    )
    page.get_by_role("button", name="Retry this AI request", exact=True).click()
    expect(page.locator(".chat-transcript")).to_contain_text(
        "Submit again only if you want to start a new AI request"
    )
    assert len(network.posts) == 2
    assert network.posts[1]["request_token"] == original
    assert page.locator(".chat-message.reader").count() == 1

    exhausted = _allowance("limited", requests=0, tokens=0)
    exhausted["retry_after_seconds"] = 10
    network.handler = lambda route, _payload: _finish(
        route,
        {"detail": "Your AI allowance is used up.", "usage": exhausted},
        status=429,
    )
    page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(page.locator("[data-ai-access]")).to_have_attribute("data-state", "limited")
    assert network.posts[2]["request_token"] != original
    expect(question).to_have_value("What was the introduced Newark budget year?")
    expect(mode).to_have_value("ai")
    expect(page.locator("[data-ai-quota]")).to_contain_text("0 AI requests remaining")
    expect(page.locator("[data-ai-quota]")).to_contain_text(
        "Token allowance remaining: 0."
    )
    expect(page.get_by_role("button", name="Generate AI answer")).to_be_disabled()
    mode.select_option("search")
    network.handler = lambda route, _payload: _finish(route, _answer(usage=exhausted))
    page.get_by_role("button", name="Ask the records", exact=True).click()
    expect(page.locator(".message-mode")).to_contain_text("From saved records")
    assert network.posts[3]["mode"] == "search"
    assert "request_token" not in network.posts[3]
    network.allowance = _allowance(requests=1, tokens=1000)
    page.get_by_role("button", name="Check AI availability", exact=True).click()
    expect(page.locator("[data-ai-access]")).to_have_attribute(
        "data-state", "available"
    )
    assert network.allowance_checks == 1
    assert len(network.posts) == 4
    expect(mode).to_have_value("search")
    _assert_clean(network)


@pytest.mark.parametrize("path", ["/", "/ask"])
def test_free_limit_displays_newark_retry_time_and_preserves_draft(page, path):
    network = _mount(page, path=path)
    _open_chat(page, path)
    network.handler = lambda route, _payload: route.fulfill(
        status=429,
        json={
            "detail": "This test site has reached its request limit. Try again later."
        },
        headers={"Date": "Tue, 08 Dec 2026 23:59:00 GMT", "Retry-After": "60"},
    )
    question = page.get_by_label("What would you like to know?")
    question.fill("When is the next council meeting?")
    question.press("Enter")

    message = page.locator(".chat-error .message-text")
    expect(message).to_contain_text(
        "Saved-record chat has reached its public request limit."
    )
    expect(message).to_contain_text("Dec 8, 2026")
    expect(message).to_contain_text("7:00 PM EST")
    expect(page.locator("[data-chat-status]")).to_have_text(
        "Your question and answer mode have been kept."
    )
    expect(question).to_have_value("When is the next council meeting?")
    expect(page.get_by_label("Answer mode", exact=True)).to_have_value("search")
    expect(page.locator("[data-ai-access]")).to_have_attribute(
        "data-state", "available"
    )
    assert len(network.posts) == 1
    _assert_clean(network)
