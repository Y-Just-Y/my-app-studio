"""Controlled iframe lifecycle in Chromium; this does not test real footage."""

from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import expect
import pytest

from app import assets, branding, civic_meeting_media

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://meeting-media.test"
PLAYER = (
    "https://newark.granicus.com/MediaPlayer.php?view_id=2&clip_id=813"
    "&autostart=0&embed=1"
)
pytestmark = pytest.mark.e2e
POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; frame-src https://newark.granicus.com "
    "https://www.youtube-nocookie.com; base-uri 'none'; frame-ancestors 'none'"
)


def _mount(page, *, meeting_time="6:30 PM"):
    environment = Environment(
        loader=FileSystemLoader(ROOT / "app/templates"),
        autoescape=select_autoescape(["html"]),
    )
    environment.globals["asset_url"] = assets.asset_url
    value = civic_meeting_media.for_source(
        {
            "source_id": "newark-meeting-302235",
            "fetched_at": "2026-12-02T05:00:00+00:00",
            "metadata": {
                "kind": "meeting",
                "meeting_date": "2026-11-24",
                "meeting_time": meeting_time,
            },
        }
    )
    markup = environment.from_string(
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<link rel="stylesheet" href="/brand.css">'
        '<link rel="stylesheet" href="{{ asset_url(\'site.css\') }}">'
        '<link rel="stylesheet" href="{{ asset_url(\'civic-meeting-media.css\') }}">'
        "<script src=\"{{ asset_url('civic-meeting-media.js') }}\" defer></script>"
        '</head><body><main class="wrap"><h1>Controlled meeting fixture</h1>'
        '{% include "meeting_media.html" %}</main></body></html>'
    ).render(media=value)
    network = SimpleNamespace(players=[], errors=[], csp=[])

    def respond(route):
        parsed = urlsplit(route.request.url)
        if route.request.url == PLAYER:
            network.players.append(route.request.url)
            route.fulfill(
                content_type="text/html",
                body="<!doctype html><p>Controlled player response; no footage</p>",
            )
        elif route.request.url == ORIGIN + "/":
            route.fulfill(
                content_type="text/html",
                body=markup,
                headers={"Content-Security-Policy": POLICY},
            )
        elif route.request.url == ORIGIN + "/brand.css":
            route.fulfill(content_type="text/css", body=branding.stylesheet())
        elif parsed.netloc == "meeting-media.test" and parsed.path in {
            "/static/site.css",
            "/static/civic-meeting-media.css",
            "/static/civic-meeting-media.js",
        }:
            route.fulfill(
                content_type=(
                    "application/javascript"
                    if parsed.path.endswith(".js")
                    else "text/css"
                ),
                body=(ROOT / "app" / parsed.path.lstrip("/")).read_bytes(),
            )
        else:
            route.abort()
            pytest.fail("Unexpected controlled player request: " + route.request.url)

    page.on("pageerror", lambda error: network.errors.append(str(error)))
    page.on(
        "console",
        lambda item: (
            network.csp.append(item.text)
            if "Content Security Policy" in item.text
            else None
        ),
    )
    page.route("**/*", respond)
    page.goto(ORIGIN + "/")
    expect(
        page.get_by_role("heading", name="Controlled meeting fixture")
    ).to_be_visible()
    return network


def test_official_player_needs_explicit_load_and_can_be_unloaded(page):
    """The controlled frame needs a click and cannot duplicate automatically."""
    network = _mount(page)
    expect(page.locator("iframe")).to_have_count(0)
    assert network.players == []
    expect(
        page.get_by_text("Matched official archive link", exact=False)
    ).to_be_visible()
    load = page.get_by_role("button", name="Load official player", exact=True)
    load.click()
    expect(page.locator("iframe")).to_have_count(1)
    expect(page.locator("iframe")).to_have_attribute("src", PLAYER)
    expect(page.locator("iframe")).to_have_attribute("referrerpolicy", "no-referrer")
    expect(page.locator("iframe")).to_have_attribute(
        "sandbox", "allow-scripts allow-same-origin allow-presentation"
    )
    expect(
        page.frame_locator("iframe").get_by_text(
            "Controlled player response; no footage"
        )
    ).to_be_visible()
    expect(load).to_be_disabled()
    load.evaluate("node => node.dispatchEvent(new MouseEvent('click', {bubbles:true}))")
    assert network.players == [PLAYER]
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert (
        page.locator(".meeting-media").evaluate(
            "node => parseFloat(getComputedStyle(node).fontSize)"
        )
        >= 16
    )
    page.get_by_role("button", name="Unload player", exact=True).click()
    expect(page.locator("iframe")).to_have_count(0)
    expect(load).to_be_enabled()
    expect(load).to_be_focused()
    assert network.players == [PLAYER]
    assert network.errors == network.csp == []


def test_missing_or_corrupt_link_never_creates_an_iframe(page):
    """A different saved schedule cannot inherit the curated recording."""
    network = _mount(page, meeting_time="12:30 PM")
    expect(page.get_by_text(civic_meeting_media.MISSING_RECORDING)).to_be_visible()
    expect(page.locator("iframe, [data-load-meeting-player]")).to_have_count(0)
    assert network.players == []
    assert network.errors == network.csp == []


def test_client_revalidates_player_before_creating_frame(page):
    """Mutating a safe rendered URL cannot authorize a private-address frame."""
    network = _mount(page)
    load = page.get_by_role("button", name="Load official player", exact=True)
    load.evaluate("node => {node.dataset.playerUrl='https://127.0.0.1/private';}")
    load.click()
    expect(page.locator("[data-meeting-player-status]")).to_contain_text(
        "cannot be opened here"
    )
    expect(page.locator("iframe")).to_have_count(0)
    assert network.players == []
    assert network.errors == network.csp == []


def test_no_javascript_keeps_official_recording_and_archive_links(browser):
    """Official links work when the progressive player is unavailable."""
    context = browser.new_context(java_script_enabled=False)
    page = context.new_page()
    network = _mount(page)
    expect(
        page.get_by_role("link", name="Open recording on Granicus ↗")
    ).to_have_attribute(
        "href",
        "https://newark.granicus.com/MediaPlayer.php?view_id=2&clip_id=813"
        "&meta_id=722902",
    )
    expect(
        page.get_by_role("link", name="Search the official recording archive ↗")
    ).to_be_visible()
    expect(page.locator("[data-load-meeting-player]")).to_be_hidden()
    expect(page.locator("iframe")).to_have_count(0)
    assert network.players == []
    assert network.errors == network.csp == []
    context.close()
