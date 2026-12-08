"""Real homepage assets with synthetic public readings; no provider/model calls."""

from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from playwright.sync_api import expect
import pytest
from starlette.requests import Request

from app import civic_ai, civic_live, civic_preferences
from app.features import civic

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]


def _landing(state="scheduled"):
    """These explicit fixtures test presentation, not real schedule accuracy."""
    return {
        "meeting": {
            "label": "Controlled Municipal Council meeting",
            "time_label": "December 9, 2026 · 12:30 PM Eastern",
            "location": "Controlled Council Chamber",
            "url": "/meetings/newark-meeting-71",
            "note": "A saved schedule; occurrence and a live webcast are unconfirmed.",
            "status": state,
            "calendar_url": "https://www.newarknj.gov/166/Office-of-the-City-Clerk",
        },
        "weather": {
            "temperature": "48°F",
            "condition": "Controlled cloudy model reading",
            "observed_label": "Model time: December 8, 2026",
            "stale": True,
            "url": "/sources/feeds/weather",
        },
        "spotlights": [
            {
                "title": "Controlled council agenda",
                "summary": "Selected saved topics and their reported status.",
                "label": "Council record",
                "href": "/meetings/newark-meeting-71",
                "question": "What happened in the December 2, 2026 council meeting?",
                "source_href": "https://webapi.legistar.com/v1/newark/events/71",
            },
            {
                "title": "Introduced 2026 budget",
                "summary": "Proposed amounts retain their introduced status.",
                "label": "Public money",
                "href": "/sources/records/newark-budget-2026-introduced-summary",
                "question": "What is Newark's introduced 2026 budget total?",
            },
            {
                "title": "Newark in Census estimates",
                "summary": "Survey estimates retain their year and margins of error.",
                "label": "City context",
                "href": "/sources/feeds/census",
                "question": "What is Newark's saved Census population estimate?",
            },
        ],
    }


def _mount(page, client, monkeypatch, *, member=False, state="scheduled"):
    """Use an isolated app/template; a synthetic member only renders preview UI."""

    def forbidden(*_args, **_kwargs):
        pytest.fail("Landing interactions must not call a model or refresh sources.")

    monkeypatch.setattr(civic_ai, "generate_response", forbidden)
    monkeypatch.setattr(civic_ai, "embed_texts", forbidden)
    monkeypatch.setattr(civic_live, "refresh", forbidden)
    monkeypatch.setattr(
        client.app.state,
        "current_user",
        lambda _request: (
            {"username": "controlled-preview", "role": "member"} if member else None
        ),
    )
    client.app.state.live_reload = False
    origin = str(client.base_url).rstrip("/")
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "scheme": "http",
            "headers": [],
            "app": client.app,
        }
    )
    markup = client.app.state.templates.get_template("home.html").render(
        request=request,
        civic=civic.status(request),
        live=civic_live.snapshot(client.app.state.civic_database),
        landing=_landing(state),
        dashboard_layout=civic_preferences.default_layout(),
        dashboard_editable=member,
        dashboard_owner_marker="controlled-preview" if member else "anonymous",
    )
    network = SimpleNamespace(requests=[], errors=[], csp=[])

    def deliver(route):
        network.requests.append((route.request.method, route.request.url))
        assert route.request.url.startswith(origin + "/")
        assert route.request.method == "GET"
        path = urlsplit(route.request.url).path
        response = client.get(path)
        route.fulfill(
            status=response.status_code,
            body=markup.encode() if path == "/" else response.content,
            headers={
                key: response.headers[key]
                for key in ("content-type", "content-security-policy")
                if key in response.headers
            },
        )

    page.on("pageerror", lambda error: network.errors.append(str(error)))
    page.on(
        "console",
        lambda entry: (
            network.csp.append(entry.text)
            if "Content Security Policy" in entry.text
            else None
        ),
    )
    page.route("**/*", deliver)
    page.goto(origin)
    return network


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_landing_readings_sources_and_prompt_are_usable_at_both_widths(
    page, client, monkeypatch, scheme
):
    """Readings stay dated, layout fits and a source shortcut only fills the chat."""
    page.emulate_media(color_scheme=scheme)
    network = _mount(page, client, monkeypatch)
    expect(page.get_by_role("heading", level=1)).to_have_text(
        "Local decisions. Clearer context."
    )
    expect(page.locator("html")).to_have_css("color-scheme", scheme)
    expect(page.locator(".landing-weather strong")).to_have_text("48°F")
    expect(page.locator(".landing-weather-stale")).to_be_visible()
    expect(page.locator(".landing-weather a")).to_have_text(
        "Model time: December 8, 2026"
    )
    expect(page.locator(".landing-meeting-status")).to_have_text("Next scheduled")
    expect(page.get_by_text("Confirmed live", exact=True)).to_have_count(0)
    expect(page.locator(".landing-source-card")).to_have_count(3)
    expect(page.locator("[data-dashboard-widget]")).to_have_count(7)
    clock = page.locator("[data-landing-clock]")
    initial = clock.get_attribute("datetime")
    expect(clock).not_to_have_attribute("datetime", initial)
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 844})
        page.evaluate("window.scrollTo(0, 0)")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.locator(".landing-source-card > p:not(.eyebrow)").evaluate_all(
            "nodes => nodes.every(node => parseFloat(getComputedStyle(node).fontSize) >= 16)"
        )
        assert page.locator(".landing-source-ask").evaluate_all(
            "nodes => nodes.every(node => node.getBoundingClientRect().height >= 44)"
        )
        preview = ROOT / "runtime" / f"landing-ui-{scheme}-{width}.png"
        preview.parent.mkdir(exist_ok=True)
        page.screenshot(path=str(preview))
        page.locator(".landing-spotlights").scroll_into_view_if_needed()
        page.screenshot(
            path=str(ROOT / "runtime" / f"landing-ui-{scheme}-{width}-sources.png")
        )
    shortcut = page.get_by_role(
        "link", name="Ask Newark about Controlled council agenda"
    )
    shortcut.focus()
    page.keyboard.press("Enter")
    expect(page.locator("[data-widget-dialog]")).to_be_visible()
    expect(page.get_by_label("What would you like to know?")).to_have_value(
        _landing()["spotlights"][0]["question"]
    )
    expect(page.get_by_label("Answer mode", exact=True)).to_have_value("search")
    page.get_by_label("What would you like to know?").fill(
        "Keep my own unsent question"
    )
    page.keyboard.press("Escape")
    page.get_by_role("link", name="Ask Newark about Introduced 2026 budget").click()
    expect(page.get_by_label("What would you like to know?")).to_have_value(
        "Keep my own unsent question"
    )
    assert not any("/api/civic/chat" in url for _, url in network.requests)
    assert not network.errors and not network.csp


def test_layout_controls_follow_all_seven_sections_and_preview_still_reorders(
    page, client, monkeypatch
):
    """Bottom controls retain keyboard preview behavior without account writes."""
    network = _mount(page, client, monkeypatch, member=True)
    assert page.locator("[data-dashboard-grid]").evaluate(
        "grid => Boolean(grid.compareDocumentPosition("
        "document.querySelector('.dashboard-layout-tools')) & Node.DOCUMENT_POSITION_FOLLOWING)"
    )
    customize = page.get_by_role("button", name="Customize dashboard", exact=True)
    customize.focus()
    page.keyboard.press("Enter")
    expect(page.locator("[data-live-dashboard]")).to_have_attribute(
        "data-layout-editing", "true"
    )
    page.get_by_role("button", name="Move Weather and clock up", exact=True).click()
    assert page.locator("[data-dashboard-widget]").evaluate_all(
        "nodes => nodes.map(node => node.dataset.widgetKey)"
    ) == ["snapshot", "council", "meeting", "budget", "census", "weather", "economy"]
    expect(
        page.locator(".dashboard-layout-tools").get_by_role(
            "link", name="Dashboard settings", exact=True
        )
    ).to_have_attribute("href", "/settings/dashboard")
    assert not any(method == "POST" for method, _ in network.requests)
    assert not network.errors and not network.csp


def test_reduced_motion_keeps_photo_meeting_and_chat_usable(page, client, monkeypatch):
    page.emulate_media(reduced_motion="reduce")
    page.set_viewport_size({"width": 390, "height": 844})
    _mount(page, client, monkeypatch)
    expect(page.locator("body")).not_to_contain_text("Independent student project")
    expect(page.locator("[data-landing-date]")).to_be_visible()
    photo = page.locator(".landing-city-photo img")
    expect(photo).to_be_visible()
    assert photo.evaluate("img => img.decode().then(() => img.naturalWidth > 0)")
    expect(photo).to_have_css("animation-name", "none")
    expect(page.get_by_role("link", name="Official calendar").first).to_be_visible()
    page.get_by_role("link", name="Open Ask Newark", exact=True).click()
    dialog = page.locator("[data-widget-dialog]")
    expect(dialog).to_be_visible()
    assert dialog.evaluate("el => el.getAnimations().length === 0")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()


def test_legistar_status_refresh_keeps_calendar_link_focused(page, client, monkeypatch):
    """Update the footer from a saved observation without starting a check."""
    snapshot = civic_live.snapshot
    check = {
        "status": "available",
        "label": "Available",
        "detail": "The calendar page responded.",
        "checked_at": "2026-12-08T20:40:00+00:00",
        "url": "https://newark.legistar.com/Calendar.aspx",
    }
    monkeypatch.setattr(
        civic_live,
        "snapshot",
        lambda database: {**snapshot(database), "legistar_status": check.copy()},
    )
    network = _mount(page, client, monkeypatch)
    status = page.get_by_role("region", name="Newark Legistar calendar status")
    expect(status).to_have_attribute("id", "legistar-status")
    expect(status.locator(".legistar-state")).to_have_text("Available")
    expect(status.locator("time")).to_have_text("Dec 8, 2026 · 3:40 PM EST")
    link = status.get_by_role("link", name="Open the city calendar")
    expect(link).to_have_attribute("href", check["url"])
    link.focus()
    check.update(
        status="overdue", label="Check overdue", detail="Awaiting a new check."
    )
    with page.expect_response(lambda result: result.url.endswith("/live-dashboard")):
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(status.locator(".legistar-state")).to_have_text("Check overdue")
    expect(link).to_be_focused()
    expect(status.locator("time")).to_have_attribute("datetime", check["checked_at"])
    assert not network.errors and not network.csp
