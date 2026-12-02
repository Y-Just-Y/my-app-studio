"""Real isolated account-layout changes, including live refresh and no-JS settings."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import uuid

import pytest
from playwright.sync_api import expect

from app import security
from app.settings import Settings
from test_browser import server

pytestmark = pytest.mark.e2e
KEYS = ["snapshot", "council", "meeting", "budget", "census", "economy", "weather"]


def _weather():
    instant = datetime.now(timezone.utc)
    stamp = instant.isoformat()
    today = instant.astimezone(ZoneInfo("America/New_York")).date()
    return {
        "schema_version": 1,
        "sources": {
            "weather": {
                "payload": {
                    "as_of": stamp,
                    "source_updated_at": None,
                    "source_url": "https://open-meteo.com/en/docs",
                    "data": {
                        "current": {
                            "as_of": stamp,
                            "temperature_f": "42.0",
                            "apparent_temperature_f": "38.0",
                            "weather_code": 0,
                            "is_day": True,
                            "wind_mph": "0",
                            "precipitation_in": "0",
                        },
                        "forecast": [
                            {
                                "date": (today + timedelta(days=index + 1)).isoformat(),
                                "condition": "Overcast",
                                "scene": "cloudy",
                                "high_f": "45.0",
                                "low_f": "31.0",
                                "rain_chance_pct": "0",
                            }
                            for index in range(3)
                        ],
                    },
                },
                "fetched_at": stamp,
                "last_attempt_at": stamp,
                "error_code": None,
            }
        },
    }


def _login(page, server, username, password):
    page.goto(server.url + "/login")
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page.get_by_role("heading", name="Your member space")).to_be_visible()
    page.goto(server.url)


def _order(page):
    return page.locator("[data-dashboard-widget]").evaluate_all(
        "nodes => nodes.map(node => node.dataset.widgetKey)"
    )


def _widget(page, key):
    return page.locator('[data-dashboard-widget][data-widget-key="' + key + '"]')


def test_account_layout_reorder_hide_resize_refresh_conflict_and_nojs_reset(
    page, browser, server
):
    """Real saved layouts stay account scoped and survive refreshed source fragments."""
    path = Path(server.environment["CIVIC_DATABASE"]).with_name("civic-live.json")
    old = path.read_bytes() if path.exists() else None
    weather = _weather()
    path.write_text(json.dumps(weather), encoding="utf-8")
    settings = Settings(
        mode="development",
        origin=server.url,
        database=Path(server.environment["APP_DATABASE"]),
        secret=server.environment["APP_SECRET"],
    )
    suffix = uuid.uuid4().hex[:8]
    owner, other = "widgetowner_" + suffix, "widgetother_" + suffix
    password = "disposable widget browser test passphrase"
    for username in (owner, other):
        security.signup(settings, username, password)
    other_context = browser.new_context()
    nojs_context = browser.new_context(java_script_enabled=False)
    other_page, nojs_page = other_context.new_page(), nojs_context.new_page()
    stale = page.context.new_page()
    errors, csp, paid_posts = [], [], []

    def observe(target):
        target.on("pageerror", lambda error: errors.append(str(error)))
        target.on(
            "console",
            lambda entry: (
                csp.append(entry.text)
                if "Content Security Policy" in entry.text
                else None
            ),
        )
        target.on(
            "request",
            lambda request: (
                paid_posts.append(request.url)
                if request.method == "POST"
                and ("/api/civic/chat" in request.url or "/summary" in request.url)
                else None
            ),
        )

    for target in (page, stale, other_page, nojs_page):
        observe(target)
    try:
        page.goto(server.url)
        assert _order(page) == KEYS
        expect(page.get_by_role("button", name="Customize dashboard")).to_have_count(0)
        _login(page, server, owner, password)
        page.get_by_role("button", name="Customize dashboard", exact=True).click()
        for _ in range(6):
            page.get_by_role(
                "button", name="Move Weather and clock up", exact=True
            ).click()
        assert _order(page)[0] == "weather"
        page.get_by_label("Width for Weather and clock", exact=True).select_option(
            "wide"
        )
        page.get_by_role(
            "button", name="Hide Introduced city budget", exact=True
        ).click()
        expect(_widget(page, "budget")).to_be_hidden()
        second = page.locator("[data-clock-second]")
        before = second.get_attribute("transform")
        expect(second).not_to_have_attribute("transform", before)
        page.get_by_role("button", name="Save layout", exact=True).click()
        expect(page.locator("[data-layout-status]")).to_have_text(
            "Your dashboard layout is saved."
        )
        page.reload()
        assert _order(page)[0] == "weather"
        expect(_widget(page, "weather")).to_have_attribute("data-widget-width", "wide")
        expect(_widget(page, "budget")).to_be_hidden()
        _login(other_page, server, other, password)
        assert _order(other_page) == KEYS
        expect(_widget(other_page, "budget")).to_be_visible()

        stale.goto(server.url)
        stale.get_by_role("button", name="Customize dashboard", exact=True).click()
        stale.get_by_role(
            "button", name="Hide Census city comparisons", exact=True
        ).click()
        page.get_by_role("button", name="Customize dashboard", exact=True).click()
        page.get_by_role("button", name="Hide Wider economy", exact=True).click()
        page.get_by_role("button", name="Save layout", exact=True).click()
        expect(page.locator("[data-layout-status]")).to_have_text(
            "Your dashboard layout is saved."
        )
        stale.get_by_role("button", name="Save layout", exact=True).click()
        expect(stale.locator("[data-layout-status]")).to_contain_text(
            "Another tab changed your dashboard"
        )
        expect(_widget(stale, "census")).to_be_hidden()
        expect(stale.locator("[data-live-dashboard]")).to_have_attribute(
            "data-layout-editing", "true"
        )
        stale.get_by_role("button", name="Cancel changes", exact=True).click()
        expect(_widget(stale, "census")).to_be_visible()
        expect(_widget(stale, "economy")).to_be_hidden()

        # A real same-origin partial refresh must keep an unsaved layout preview.
        page.get_by_role("button", name="Customize dashboard", exact=True).click()
        up = page.get_by_role("button", name="Move Council agenda up", exact=True)
        up.focus()
        page.keyboard.press("Enter")
        preview = _order(page)
        weather["sources"]["weather"]["payload"]["data"]["current"][
            "temperature_f"
        ] = "44.0"
        path.write_text(json.dumps(weather), encoding="utf-8")
        with page.expect_response(
            lambda response: response.url == server.url + "/live-dashboard"
        ):
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        assert _order(page) == preview
        expect(page.locator("[data-live-dashboard]")).to_have_attribute(
            "data-layout-editing", "true"
        )
        page.get_by_role("button", name="Save layout", exact=True).click()
        expect(page.locator("[data-layout-status]")).to_have_text(
            "Your dashboard layout is saved."
        )
        with page.expect_response(
            lambda response: response.url == server.url + "/live-dashboard"
        ):
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator(".weather-temperature")).to_contain_text("44.0")
        assert _order(page) == preview

        # The complete form works with JavaScript disabled, including unhiding.
        _login(nojs_page, server, owner, password)
        nojs_page.get_by_role("navigation", name="Main navigation").get_by_role(
            "link", name="Dashboard settings", exact=True
        ).click()
        for index, key in enumerate(KEYS, 1):
            label = {
                "snapshot": "Source snapshot",
                "council": "Council agenda",
                "meeting": "Next listed meeting",
                "budget": "Introduced city budget",
                "census": "Census city comparisons",
                "economy": "Wider economy",
                "weather": "Weather and clock",
            }[key]
            nojs_page.get_by_label("Position for " + label, exact=True).fill(str(index))
        nojs_page.get_by_label("Show Introduced city budget", exact=True).check()
        nojs_page.get_by_label("Width for Weather and clock", exact=True).select_option(
            "standard"
        )
        nojs_page.get_by_role("button", name="Save layout", exact=True).click()
        expect(nojs_page.get_by_role("status")).to_contain_text("layout was saved")
        nojs_page.goto(server.url)
        assert _order(nojs_page) == KEYS
        expect(_widget(nojs_page, "budget")).to_be_visible()
        expect(_widget(nojs_page, "weather")).to_have_attribute(
            "data-widget-width", "standard"
        )
        nojs_page.goto(server.url + "/settings/dashboard")
        nojs_page.get_by_role("button", name="Reset to defaults", exact=True).click()
        nojs_page.goto(server.url)
        assert _order(nojs_page) == KEYS
        for key in KEYS:
            expect(_widget(nojs_page, key)).to_be_visible()
        page.reload()
        assert _order(page) == KEYS
        for width in (1440, 390):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        other_page.reload()
        assert _order(other_page) == KEYS
        assert not errors
        assert not csp
        assert not paid_posts
    finally:
        stale.close()
        other_context.close()
        nojs_context.close()
        if old is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(old)
