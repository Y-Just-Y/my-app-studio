"""Real Chromium portfolio navigation/layout with isolated, local page delivery."""

from urllib.parse import urlsplit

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
    profile = page.get_by_role("link", name="View GitHub profile")
    expect(profile).to_be_focused()
    expect(profile).to_have_attribute("href", "https://github.com/Y-Just-Y")
    page.keyboard.press("Tab")
    email = page.get_by_role("link", name="Email Derrick · dfp@njit.edu")
    expect(email).to_be_focused()
    expect(email).to_have_attribute("href", "mailto:dfp@njit.edu")
    expect(page.locator('a[href^="mailto:"]')).to_have_count(1)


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
