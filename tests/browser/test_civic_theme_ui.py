"""Appearance choices across a real signed-in session, with and without JS."""

from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect
import pytest

from app import security
from app.settings import Settings
from test_browser import server
from test_dashboard_layout_ui import _login

pytestmark = pytest.mark.e2e


def test_theme_saves_in_place_and_follows_account_across_devices(page, browser, server):
    username = "themepreview_" + uuid4().hex[:8]
    password = "disposable account for the appearance browser test"
    security.signup(
        Settings(
            mode="development",
            origin=server.url,
            database=Path(server.environment["APP_DATABASE"]),
            secret=server.environment["APP_SECRET"],
        ),
        username,
        password,
    )
    _login(page, server, username, password)
    page.goto(server.url + "/settings/dashboard")
    page.emulate_media(color_scheme="light")
    root = page.locator("html")
    status = page.locator("[data-appearance-status]")
    expect(page.get_by_role("radio", name="Auto")).to_be_checked()
    expect(root).to_have_css("color-scheme", "light")
    position = page.get_by_label("Position for Source snapshot", exact=True)
    position.fill("4")

    # Two immediate changes exercise serialization while keeping the layout draft.
    page.locator("[data-appearance-settings]").evaluate("""form => {
          form.querySelector('[value=light]').click();
          form.querySelector('[value=dark]').click();
        }""")
    expect(root).to_have_attribute("data-theme", "dark")
    expect(root).to_have_css("color-scheme", "dark")
    expect(status).to_have_text("Appearance saved.")
    expect(position).to_have_value("4")

    other_device = browser.new_context(java_script_enabled=False, color_scheme="light")
    try:
        native = other_device.new_page()
        _login(native, server, username, password)
        expect(native.locator("html")).to_have_css("color-scheme", "dark")
        native.goto(server.url + "/settings/dashboard")
        expect(native.get_by_role("radio", name="Dark")).to_be_checked()
        native.get_by_role("radio", name="Auto").check()
        native.get_by_role("button", name="Save appearance").click()
        expect(native.locator("[data-appearance-status]")).to_have_text(
            "Appearance saved."
        )
        expect(native.locator("html")).to_have_css("color-scheme", "light")
    finally:
        other_device.close()

    page.reload()
    expect(root).to_have_attribute("data-theme", "auto")
    page.emulate_media(color_scheme="dark")
    expect(root).to_have_css("color-scheme", "dark")
    page.emulate_media(color_scheme="light")
    expect(root).to_have_css("color-scheme", "light")
    page.route(
        "**/settings/appearance",
        lambda route: route.fulfill(status=503, body="Unavailable"),
        times=1,
    )
    page.get_by_role("radio", name="Dark").check()
    expect(status).to_contain_text("Couldn’t confirm")
    expect(page.get_by_role("radio", name="Auto")).to_be_checked()
    expect(root).to_have_attribute("data-theme", "auto")
