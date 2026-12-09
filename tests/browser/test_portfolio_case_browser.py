"""Real Chromium portfolio navigation/layout with isolated, local page delivery."""

import hashlib
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect
import pytest

pytestmark = pytest.mark.e2e


def _visit(page, client, path):
    origin = str(client.base_url).rstrip("/")
    client.app.state.live_reload = False

    def deliver(route):
        request = route.request
        assert request.method == "GET"
        assert request.url.startswith(origin + "/")
        response = client.get(urlsplit(request.url).path)
        route.fulfill(
            status=response.status_code,
            body=response.content,
            headers={
                key: response.headers[key]
                for key in ("content-type", "content-security-policy")
                if key in response.headers
            },
        )

    page.route("**/*", deliver)
    page.goto(origin + path)


def test_contact_is_keyboard_reachable_and_keeps_approved_email_and_profile(
    page, client
):
    """Keyboard navigation reaches the public profile and approved email links."""
    _visit(page, client, "/portfolio")
    contact = page.get_by_role("navigation", name="Main navigation").get_by_role(
        "link", name="Contact", exact=True
    )
    for _ in range(10):
        page.keyboard.press("Tab")
        if contact.evaluate("element => element === document.activeElement"):
            break
    expect(contact).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#contact")).to_be_in_viewport()
    page.keyboard.press("Tab")
    linkedin = page.locator("#contact").get_by_role("link", name="Connect on LinkedIn")
    expect(linkedin).to_be_focused()
    expect(linkedin).to_have_attribute(
        "href", "https://www.linkedin.com/in/derrick-parker-032968354/"
    )
    page.keyboard.press("Tab")
    email = page.get_by_role("link", name="Email Derrick · dfp@njit.edu")
    expect(email).to_be_focused()
    expect(email).to_have_attribute("href", "mailto:dfp@njit.edu")
    expect(page.locator('a[href^="mailto:"]')).to_have_count(1)
    page.keyboard.press("Tab")
    profile = page.get_by_role("link", name="View GitHub profile")
    expect(profile).to_be_focused()
    expect(profile).to_have_attribute("href", "https://github.com/Y-Just-Y")


def test_new_cases_open_from_home_and_remain_legible_at_390px(page, client):
    """Case navigation and body sizes work at desktop and narrow widths."""
    _visit(page, client, "/portfolio")
    for label, heading in (
        ("Read the RAG case study", "Newark Civic Pulse."),
        ("Read the group case study", "Newark Briefing Desk."),
    ):
        page.goto(str(client.base_url).rstrip("/") + "/portfolio")
        page.get_by_role("link", name=label).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(heading)
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 844})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            font_sizes = page.locator(
                ".case-prose > p:not(.case-footnote), .case-layers p, .case-pipeline p"
            ).evaluate_all(
                "elements => elements.map(element => "
                "parseFloat(getComputedStyle(element).fontSize))"
            )
            assert font_sizes and min(font_sizes) >= 16
        expect(page.get_by_role("link", name="Contact & profiles")).to_have_attribute(
            "href", "/portfolio#contact"
        )


def test_civic_case_shows_unchanged_dated_images_and_keyboard_history(page, client):
    """Public screenshots load locally at both sizes; old evidence stays collapsed."""
    _visit(page, client, "/portfolio/projects/rag")
    root = Path(__file__).resolve().parents[2]
    images = page.locator(".rag-case .rag-screenshots img")
    expect(images).to_have_count(2)
    for position, original in enumerate(
        (
            "civic-context-controls-2026-12-03.jpg",
            "civic-context-summary-2026-12-03.jpg",
        )
    ):
        screenshot = images.nth(position)
        screenshot.scroll_into_view_if_needed()
        expect(screenshot).to_have_js_property("naturalWidth", 1280)
        expect(screenshot).to_have_js_property("naturalHeight", 720)
        expect(screenshot).to_have_attribute("loading", "lazy")
        expect(screenshot).to_have_attribute("width", "1280")
        expect(screenshot).to_have_attribute("height", "720")
        assert len(screenshot.get_attribute("alt")) > 40
        source = urlsplit(screenshot.get_attribute("src"))
        expected = (root / "docs" / "checks" / "images" / original).read_bytes()
        assert client.get(source.path).content == expected
        assert parse_qs(source.query)["v"] == [hashlib.sha256(expected).hexdigest()]
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        for screenshot in images.all():
            size = screenshot.bounding_box()
            assert size["width"] <= width and size["height"] > 0
            assert abs(size["width"] / size["height"] - 1280 / 720) < 0.02
        captions = page.locator(".rag-screenshots figcaption")
        expect(captions.nth(0)).to_contain_text("December 3 hosted check")
        assert captions.evaluate_all(
            "nodes => nodes.every(node => "
            "parseFloat(getComputedStyle(node).fontSize) >= 14)"
        )
    history = page.locator(".rag-history")
    expect(history).not_to_have_attribute("open")
    trace = history.locator("code")
    expect(trace).to_be_hidden()
    summary = history.locator("summary")
    summary.focus()
    page.keyboard.press("Enter")
    expect(history).to_have_attribute("open", "")
    expect(trace).to_be_visible()
    expect(trace).to_have_text("newark-meeting-302235-v1-001")
    assert summary.evaluate("node => getComputedStyle(node).outlineStyle") != "none"
    page.keyboard.press("Enter")
    expect(trace).to_be_hidden()


def test_branded_project_cards_open_the_correct_live_links_on_a_phone(page, client):
    """Both project cards lead to readable cases and the ASTERI Store Bot note."""
    page.set_viewport_size({"width": 390, "height": 844})
    _visit(page, client, "/portfolio")
    expect(page.locator(".brand-grid .brand-card")).to_have_count(2)
    for project, action, destination in (
        (
            "Newark Civic Pulse",
            "Visit Newark Civic Pulse",
            "https://civic.lwdgyasteri.com/",
        ),
        ("LWDGY ASTERI", "Visit the ASTERI storefront", "https://lwdgyasteri.com/"),
    ):
        page.goto(str(client.base_url).rstrip("/") + "/portfolio")
        page.get_by_role("link", name=project).click()
        expect(page.get_by_role("heading", level=1)).to_contain_text(project)
        expect(page.get_by_role("link", name=action)).to_have_attribute(
            "href", destination
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("link", name="Store Bot", exact=True).click()
    note = page.get_by_role("region", name="LWDGY Store Bot")
    expect(note).to_be_in_viewport()
    expect(note).to_contain_text("In development")
