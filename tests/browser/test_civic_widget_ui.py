"""Real Chromium widget journeys with controlled HTTP; no paid/model requests."""

import uuid

from playwright.sync_api import expect
import pytest

from test_civic_chat_ui import (
    ORIGIN,
    _allowance,
    _answer,
    _assert_clean,
    _finish,
    _mount,
)

pytestmark = pytest.mark.e2e


def _open(page):
    page.get_by_role("button", name="Open Ask Newark", exact=True).click()
    expect(page.get_by_role("dialog", name="Ask Newark", exact=True)).to_be_visible()


@pytest.mark.parametrize("path", ["/ask", "/"])
def test_enter_sends_once_and_shift_enter_preserves_newlines(page, path):
    """Both chat views respect composition, multiline entry and pending requests."""
    network = _mount(page, path=path, signed_in=False)
    if path != "/ask":
        _open(page)
    question = page.get_by_label("What would you like to know?")
    question.fill("When is the next council meeting?")
    question.press("Shift+Enter")
    expect(question).to_have_value("When is the next council meeting?\n")
    assert network.posts == []
    question.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
    question.dispatch_event("keydown", {"key": "Enter", "keyCode": 229})
    question.dispatch_event("keydown", {"key": "Enter", "repeat": True})
    assert network.posts == []
    with page.expect_request(ORIGIN + "/api/civic/chat"):
        question.press("Enter")
    expect(page.locator("[data-question-form]")).to_have_attribute("aria-busy", "true")
    assert network.posts == [
        {"question": "When is the next council meeting?", "mode": "search"}
    ]
    question.press("Enter")
    assert len(network.posts) == 1
    _finish(network.held.pop(), _answer())
    expect(question).to_have_value("")
    expect(page.locator(".message-mode")).to_have_text(
        "From saved records · no AI call"
    )
    assert network.allowance_checks == 0
    _assert_clean(network)


def test_widget_open_close_focus_and_mobile_make_no_chat_request(page):
    """Opening stays local, Escape restores focus, and an edited draft survives reload."""
    network = _mount(
        page,
        path="/",
        signed_in=False,
        allowance=_allowance("login_required", requests=None, tokens=None),
    )
    launcher = page.get_by_role("button", name="Open Ask Newark", exact=True)
    expect(launcher).to_be_visible()
    expect(page.locator("[data-widget-dialog]")).to_be_hidden()
    expect(page.locator("[data-civic-chat]")).to_have_count(1)
    assert network.posts == []
    assert network.allowance_checks == 0
    _open(page)
    question = page.get_by_label("What would you like to know?")
    expect(question).to_be_focused()
    question.fill("Keep this draft while I read the page")
    page.keyboard.press("Tab")
    expect(page.get_by_label("Answer mode", exact=True)).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("[data-widget-dialog]")).to_be_hidden()
    expect(launcher).to_be_focused()
    _open(page)
    expect(question).to_have_value("Keep this draft while I read the page")
    expect(page.get_by_role("link", name="Full view")).to_have_attribute("href", "/ask")
    expect(page.get_by_role("link", name="Log in for AI answers")).to_be_visible()
    expect(page.locator('#widget-answer-mode option[value="ai"]')).to_be_disabled()
    page.set_viewport_size({"width": 390, "height": 844})
    dialog = page.locator("[data-widget-dialog]")
    bounds = dialog.bounding_box()
    assert 0 <= bounds["x"] and bounds["x"] + bounds["width"] <= 390
    assert 0 <= bounds["y"] and bounds["y"] + bounds["height"] <= 844
    assert dialog.evaluate("node => node.scrollWidth <= node.clientWidth")
    assert (
        question.evaluate("node => parseFloat(getComputedStyle(node).fontSize)") >= 16
    )
    page.get_by_role("button", name="Close chat", exact=True).click()
    expect(launcher).to_be_focused()
    assert network.posts == []
    assert network.allowance_checks == 0
    assert (
        page.evaluate(
            "Object.keys(localStorage).length + Object.keys(sessionStorage).length"
        )
        == 0
    )
    _open(page)
    latest_draft = "Keep this draft after I reload"
    with page.expect_response(
        lambda response: response.url == ORIGIN + "/api/civic/conversation/draft"
        and response.request.post_data_json["draft"] == latest_draft
    ):
        question.fill(latest_draft)
    page.reload()
    expect(page.locator("[data-widget-dialog]")).to_be_hidden()
    _open(page)
    expect(question).to_have_value(latest_draft)
    assert network.posts == []
    _assert_clean(network)


def test_widget_free_answer_top_source_and_inert_internal_reader_links(page):
    """Citations open in two steps without changing the answer or making a request."""
    network = _mount(page, path="/briefings", signed_in=False)
    _open(page)
    result = _answer()
    result["answer"] = '<img src=x onerror="window.widgetInjected=true">'
    result["sources"] = [
        {
            "source_id": "newark-meeting-302235",
            "chunk_id": "newark-meeting-302235-v1-001",
            "version": 1,
            "title": "Controlled saved meeting with a long title that wraps on a phone",
            "url": "https://webapi.legistar.com/v1/newark/events/302235",
            "text": "Scheduled meeting fixture, not proof of occurrence.",
            "metadata": {"kind": "meeting", "meeting_date": "2026-11-24"},
            "fetched_at": "2026-12-01T05:00:00+00:00",
        },
        {
            "title": "<script>window.widgetInjected=true</script>",
            "url": "javascript:window.widgetInjected=true",
            "text": "An invalid source address stays inert.",
        },
        {
            **result["sources"][0],
            "source_id": "live-newark-census-2025",
            "chunk_id": "live-newark-census-2025-abcdef123456",
        },
    ]
    network.handler = lambda route, _payload: _finish(route, result)
    page.get_by_label("What would you like to know?").fill(
        "Find a saved Newark meeting"
    )
    page.get_by_role("button", name="Ask the records", exact=True).click()
    expect(page.locator(".message-mode")).to_have_text(
        "From saved records · no AI call"
    )
    assert len(network.posts) == 1
    assert network.posts[0] == {
        "question": "Find a saved Newark meeting",
        "mode": "search",
    }
    sources = page.locator(".citation-list > li")
    expect(sources).to_have_count(3)
    toggle = page.get_by_role("button", name="Click to show evidence", exact=True)
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(sources.first).to_be_hidden()
    expect(page.locator(".chat-message.assistant .message-text")).to_be_visible()
    toggle.press("Space")
    expect(page.get_by_role("button", name="Click to hide evidence")).to_be_focused()
    expect(sources.first).to_be_visible()
    expect(sources.nth(1)).to_be_hidden()
    expect(
        sources.first.get_by_role(
            "link",
            name="Controlled saved meeting with a long title that wraps on a phone",
        )
    ).to_have_attribute(
        "href",
        "/sources/records/newark-meeting-302235?version=1"
        "&chunk=newark-meeting-302235-v1-001",
    )
    expect(sources.first.locator("[data-source-period]")).to_have_text(
        "Source period: Meeting date 2026-11-24"
    )
    expect(sources.first.locator("[data-source-fetched]")).to_contain_text(
        "Dec 1, 2026"
    )
    page.get_by_text("Show 2 more sources", exact=True).click()
    expect(sources.nth(1)).to_be_visible()
    expect(page.get_by_text("Show fewer sources", exact=True)).to_be_visible()
    expect(
        sources.nth(2).get_by_role("link", name="Controlled Census fixture")
    ).to_have_attribute(
        "href", "/sources/feeds/census?reference=live-newark-census-2025-abcdef123456"
    )
    assert page.locator(".chat-transcript img, .chat-transcript script").count() == 0
    assert page.locator('.chat-transcript a[href^="javascript:"]').count() == 0
    assert page.evaluate("window.widgetInjected === undefined")
    assert network.allowance_checks == 0
    page.get_by_role("button", name="Click to hide evidence").press("Enter")
    expect(sources.first).to_be_hidden()
    toggle.click()
    expect(sources.first).to_be_visible()
    expect(sources.nth(1)).to_be_hidden()
    assert len(network.posts) == 1
    _assert_clean(network)
    page.set_viewport_size({"width": 390, "height": 844})
    target = "/sources/records/newark-meeting-302235?version=1&chunk=newark-meeting-302235-v1-001"
    page.route(
        ORIGIN + target,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body="<h1>Controlled cited source reader</h1>",
        ),
    )
    # Wrapped link centers remain clickable, including the space between lines.
    sources.first.get_by_role(
        "link", name="Controlled saved meeting with a long title that wraps on a phone"
    ).click()
    expect(page).to_have_url(ORIGIN + target)
    expect(
        page.get_by_role("heading", name="Controlled cited source reader")
    ).to_be_visible()


def test_widget_explicit_ai_single_flight_and_transport_retry_keep_nonce(page):
    """Only submit sends AI; closing cannot produce a duplicate or discard its nonce."""
    network = _mount(page, path="/research")
    _open(page)
    question = page.get_by_label("What would you like to know?")
    page.get_by_label("Answer mode", exact=True).select_option("ai")
    question.fill("Compare the dated Newark Census estimates")
    assert network.posts == []
    with page.expect_request(ORIGIN + "/api/civic/chat"):
        page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(page.locator("[data-question-form]")).to_have_attribute("aria-busy", "true")
    page.locator("[data-question-form]").evaluate(
        """form => { for (let i = 0; i < 3; i++) {
          form.dispatchEvent(new Event('submit', {bubbles:true, cancelable:true}));
        }}"""
    )
    assert len(network.posts) == 1
    first = network.posts[0]
    assert str(uuid.UUID(first["request_token"], version=4)) == first["request_token"]
    page.get_by_role("button", name="Close chat", exact=True).click()
    network.held.pop().abort("failed")
    _open(page)
    expect(page.get_by_role("button", name="Retry this AI request")).to_be_enabled()
    assert len(network.posts) == 1
    replay = {
        "detail": "That request cannot be replayed.",
        "usage": _allowance(requests=2),
    }
    network.handler = lambda route, _payload: _finish(route, replay, status=409)
    page.get_by_role("button", name="Retry this AI request", exact=True).click()
    expect(page.locator("[data-chat-status]")).to_contain_text("kept")
    assert len(network.posts) == 2
    assert network.posts[1]["request_token"] == first["request_token"]
    assert page.locator(".chat-message.reader").count() == 1
    network.handler = lambda route, _payload: _finish(
        route, _answer("ai", _allowance(requests=1, tokens=1000))
    )
    page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(page.locator(".message-mode")).to_have_text("AI-generated · fixture-model")
    assert len(network.posts) == 3
    assert network.posts[2]["request_token"] != first["request_token"]
    expect(page.locator("[data-ai-quota]")).to_contain_text("1 AI requests remaining")
    assert network.allowance_checks == 0
    _assert_clean(network)


def test_widget_expired_login_disables_ai_while_free_search_remains(page):
    """A server login boundary updates the panel; opening it never logs a user in."""
    network = _mount(page, path="/dashboard")
    _open(page)
    question = page.get_by_label("What would you like to know?")
    mode = page.get_by_label("Answer mode", exact=True)
    mode.select_option("ai")
    question.fill("What is in the saved Newark weather report?")
    network.handler = lambda route, _payload: _finish(
        route,
        {
            "detail": "Sign in to use AI answers.",
            "usage": _allowance("login_required", requests=None, tokens=None),
        },
        status=401,
    )
    page.get_by_role("button", name="Generate AI answer", exact=True).click()
    expect(page.get_by_role("link", name="Log in for AI answers")).to_be_visible()
    expect(page.get_by_role("button", name="Generate AI answer")).to_be_disabled()
    expect(page.locator('#widget-answer-mode option[value="ai"]')).to_be_disabled()
    expect(question).to_have_value("What is in the saved Newark weather report?")
    mode.select_option("search")
    network.handler = lambda route, _payload: _finish(
        route, _answer(usage=_allowance("login_required", requests=None, tokens=None))
    )
    page.get_by_role("button", name="Ask the records", exact=True).click()
    expect(page.locator(".message-mode")).to_have_text(
        "From saved records · no AI call"
    )
    assert len(network.posts) == 2
    assert network.posts[1]["mode"] == "search"
    assert "request_token" not in network.posts[1]
    _assert_clean(network)
