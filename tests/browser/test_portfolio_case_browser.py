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
    expect(page.locator('#contact a[href^="mailto:"]')).to_have_count(1)
    page.keyboard.press("Tab")
    profile = page.get_by_role("link", name="View GitHub profile")
    expect(profile).to_be_focused()
    expect(profile).to_have_attribute("href", "https://github.com/Y-Just-Y")


@pytest.mark.parametrize("width", [390, 1280])
def test_shared_header_displays_name_email_and_linkedin_on_entry(page, client, width):
    """Visitors can identify and contact Derrick from the top of every project."""
    page.set_viewport_size({"width": width, "height": 800})
    _visit(page, client, "/portfolio")
    for path in (
        "/portfolio",
        "/portfolio/projects/asteri",
        "/portfolio/projects/rag",
        "/portfolio/projects/group",
    ):
        page.goto(str(client.base_url).rstrip("/") + path)
        header = page.get_by_role("banner")
        name = header.get_by_role("link", name="Derrick Parker portfolio home")
        expect(name).to_be_in_viewport(ratio=1)
        assert name.evaluate("el => parseFloat(getComputedStyle(el).fontSize)") >= 29
        contacts = header.locator(".masthead-contact")
        email = contacts.get_by_role(
            "link", name="Email Derrick Parker at dfp@njit.edu"
        )
        linkedin = contacts.get_by_role("link", name="Derrick Parker on LinkedIn")
        expect(email).to_have_attribute("href", "mailto:dfp@njit.edu")
        expect(linkedin).to_have_attribute(
            "href", "https://www.linkedin.com/in/derrick-parker-032968354/"
        )
        for link in (email, linkedin):
            expect(link).to_be_in_viewport(ratio=1)
        identity_box = name.bounding_box()
        contact_box = contacts.bounding_box()
        assert contact_box["x"] >= identity_box["x"] + identity_box["width"]
        name_center_y = identity_box["y"] + identity_box["height"] / 2
        assert (
            contact_box["y"]
            <= name_center_y
            <= contact_box["y"] + contact_box["height"]
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_new_cases_open_from_home_and_remain_legible_at_390px(page, client):
    """Case navigation and body sizes work at desktop and narrow widths."""
    _visit(page, client, "/portfolio")
    for destination, heading in (
        ("/portfolio/projects/rag", "Newark Civic Pulse."),
        ("/portfolio/projects/group", "Newark Briefing Desk."),
    ):
        page.goto(str(client.base_url).rstrip("/") + "/portfolio")
        page.locator(f'main a[href="{destination}"]').first.click()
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


@pytest.mark.parametrize("width,height", [(390, 844), (1280, 800)])
def test_featured_projects_offer_live_sites_and_case_studies(
    page, client, width, height
):
    """An interviewer can see the first project's live link on arrival."""
    page.set_viewport_size({"width": width, "height": height})
    _visit(page, client, "/portfolio")
    expect(page.get_by_role("heading", level=1)).to_have_text("Selected work")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    cards = page.locator("#work article")
    projects = (
        (
            "LWDGY ASTERI",
            "https://lwdgyasteri.com/",
            "/portfolio/projects/asteri",
            "Open storefront",
            "Visit the ASTERI storefront",
        ),
        (
            "Newark Civic Pulse",
            "https://civic.lwdgyasteri.com/",
            "/portfolio/projects/rag",
            "Open Civic Pulse",
            "Visit Newark Civic Pulse",
        ),
    )
    for index, (project, destination, case_path, live_action, case_action) in enumerate(
        projects
    ):
        if index:
            page.goto(str(client.base_url).rstrip("/") + "/portfolio")
        card = cards.nth(index)
        expect(card.get_by_role("heading", name=project, exact=True)).to_be_visible()
        live = card.get_by_role("link", name=live_action)
        expect(live).to_have_attribute("href", destination)
        if index == 0 or width >= 1280:
            expect(live).to_be_in_viewport(ratio=1)
        case = card.get_by_role("link", name=f"{project} case study", exact=True)
        expect(case).to_have_attribute("href", case_path)
        case.click()
        expect(page.get_by_role("heading", level=1)).to_contain_text(project)
        expect(page.get_by_role("link", name=case_action)).to_have_attribute(
            "href", destination
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if case_path == "/portfolio/projects/asteri":
            page.get_by_role("link", name="Store Bot", exact=True).click()
            note = page.get_by_role("region", name="LWDGY Store Bot")
            expect(note).to_be_in_viewport()
            expect(note).to_contain_text("In development")
