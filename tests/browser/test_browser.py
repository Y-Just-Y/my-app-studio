"""Real Chromium checks; each run names its actual implemented lesson scope."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from zoneinfo import ZoneInfo

import pytest
from playwright.sync_api import expect

from app import civic_store, security
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
LEVEL = int(os.getenv("APP_TEST_LESSON", "0"))
pytestmark = pytest.mark.e2e


@dataclass
class BrowserServer:
    """Keep inherited process configuration out of assertion reports."""

    url: str
    environment: dict = field(repr=False)


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    """Start only an isolated loopback fixture with temporary account data."""
    directory = tmp_path_factory.mktemp("app-browser")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    environment = dict(
        os.environ,
        APP_MODE="development",
        APP_ORIGIN=url,
        APP_DATABASE=str(directory / "browser.sqlite3"),
        APP_SECRET="disposable-browser-test-key-" + uuid.uuid4().hex,
        STUDIO_LIVE_RELOAD="0",
        CIVIC_DATABASE=str(directory / "civic.sqlite3"),
        CIVIC_AI_ENABLED="0",
        OPENAI_API_KEY="",
    )
    with (directory / "server.log").open("w") as output:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=ROOT,
            env=environment,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(url + "/health", timeout=1) as response:
                        assert json.load(response)["status"] == "ok"
                    break
                except (OSError, urllib.error.URLError):
                    if process.poll() is not None:
                        raise RuntimeError(
                            "Isolated browser app failed to start"
                        ) from None
                    time.sleep(0.1)
            else:
                raise RuntimeError("Isolated browser app did not become ready")
            yield BrowserServer(url=url, environment=environment)
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def test_homepage_keyboard_and_mobile_layout(page, server):
    """Check real rendering/navigation, including a narrow viewport and keyboard."""
    page.goto(server.url)
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="Skip to content")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#main")).to_be_focused()
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    heights = page.locator(".button:visible").evaluate_all(
        "elements => elements.map(element => element.getBoundingClientRect().height)"
    )
    assert heights and min(heights) >= 44
    assert page.get_by_role("navigation", name="Main navigation").is_visible()
    if LEVEL >= 1:
        expect(page.get_by_text("Your Project", exact=True)).to_have_count(0)


def test_current_lesson_browser_journey(page, server):
    """Only implemented scope is claimed; stage zero is explicitly foundation only."""
    page.goto(server.url)
    if LEVEL < 2:
        primary = page.locator(".hero .button")
        destination = primary.get_attribute("href")
        assert destination and destination.startswith("#") and len(destination) > 1
        primary.click()
        expect(page.locator(destination)).to_be_in_viewport()
        assert page.request.get(server.url + "/signup").status == 404
        assert page.request.get(server.url + "/not-a-feature").status == 404
        return
    username = "browser_" + uuid.uuid4().hex[:10]
    password = "a disposable browser passphrase"
    page.goto(server.url + "/signup")
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Create account", exact=True).click()
    expect(page.get_by_role("heading", name="Log in", exact=True)).to_be_visible()
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill("the wrong disposable passphrase")
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page.get_by_role("alert")).to_be_visible()
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(
        page.get_by_role("heading", name="Your member space", exact=True)
    ).to_be_visible()
    cookies = page.context.cookies()
    session = next(cookie for cookie in cookies if cookie["name"] == "studio-session")
    assert session["httpOnly"] and session["sameSite"] == "Lax"
    if LEVEL >= 3:
        _check_role_boundary(page, server, username)
    page.goto(server.url + "/dashboard")
    page.get_by_role("button", name="Log out", exact=True).click()
    assert page.request.get(server.url + "/api/me").status == 401
    replay = page.request.get(
        server.url + "/api/me",
        headers={"Cookie": session["name"] + "=" + session["value"]},
    )
    assert replay.status == 401
    page.goto(server.url + "/dashboard")
    expect(page.get_by_role("heading", name="Log in", exact=True)).to_be_visible()


def test_civic_source_search_in_real_browser(page, server):
    """Exercise real retrieval/citations without impersonating model generation."""
    database = Path(server.environment["CIVIC_DATABASE"])
    civic_store.upsert_documents(
        database,
        [
            {
                "source_id": "browser-fixture-council",
                "title": "Synthetic council meeting · November 5, 2026",
                "url": "https://newark.legistar.com/MeetingDetail.aspx?ID=123",
                "heading": "Synthetic public meeting record",
                "text": "Municipal Council met in the Council Chamber at 12:30 PM "
                "on November 5, 2026. This is an isolated browser-test fixture.",
                "fetched_at": "2026-11-10T12:00:00+00:00",
                "metadata": {"kind": "meeting", "meeting_date": "2026-11-05"},
            }
        ],
    )
    page.goto(server.url + "/ask")
    expect(page.get_by_role("heading", name="Ask Newark.", exact=True)).to_be_visible()
    page.get_by_label("What would you like to know?").fill(
        "What time was the November 5 council meeting?"
    )
    page.get_by_role("button", name="Ask the records").click()
    expect(page.locator(".chat-transcript")).to_contain_text("12:30 PM")
    expect(page.locator(".message-mode")).to_contain_text(
        "From saved records · no AI call"
    )
    citation = page.locator(".citation-list a").first
    expect(citation).to_be_hidden()
    page.get_by_role("button", name="Click to show evidence").click()
    expect(citation).to_be_visible()
    expect(citation).to_have_attribute(
        "href",
        "/sources/records/browser-fixture-council?version=1&chunk=browser-fixture-council-v1-001",
    )
    page.get_by_label("What would you like to know?").fill(
        "What is my administrator password?"
    )
    page.get_by_role("button", name="Ask the records").click()
    expect(page.locator(".message-mode").last).to_have_text(
        "Insufficient evidence · no supported answer"
    )
    expect(page.locator(".chat-message.assistant").last).not_to_contain_text("12:30 PM")
    expect(
        page.locator(".chat-message.assistant").last.locator("[data-answer-evidence]")
    ).to_have_count(0)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_briefing_create_edit_and_private_reviewer_journey(page, browser, server):
    """Exercise a saved draft and its actual owner/reviewer boundary in Chromium."""
    civic_path = Path(server.environment["CIVIC_DATABASE"])
    civic_store.upsert_documents(
        civic_path,
        [
            {
                "source_id": "newark-meeting-900001",
                "title": "Synthetic meeting — November 24, 2026",
                "url": "https://webapi.legistar.com/v1/newark/events/900001",
                "heading": "Synthetic scheduled meeting",
                "text": "Synthetic meeting scheduled November 24, 2026 at 6:30 PM, "
                "Council Chamber. This isolated fixture does not establish occurrence.",
                "fetched_at": "2026-11-30T12:00:00+00:00",
                "metadata": {
                    "kind": "meeting",
                    "event_id": 900001,
                    "meeting_date": "2026-11-24",
                    "meeting_date_display": "November 24, 2026",
                    "meeting_time": "6:30 PM",
                    "location": "Council Chamber",
                    "agenda_status": "Final",
                },
            },
            {
                "source_id": "newark-agenda-900002",
                "title": "Synthetic housing agenda item",
                "url": "https://webapi.legistar.com/v1/newark/eventitems/900002",
                "heading": "Synthetic agenda item",
                "text": "Synthetic housing proposal is listed on this meeting's "
                "agenda. The listing does not establish passage.",
                "fetched_at": "2026-11-30T12:00:00+00:00",
                "metadata": {
                    "kind": "agenda_item",
                    "event_id": 900001,
                    "meeting_date": "2026-11-24",
                },
            },
        ],
    )
    settings = Settings(
        mode="development",
        origin=server.url,
        database=Path(server.environment["APP_DATABASE"]),
        secret=server.environment["APP_SECRET"],
    )
    suffix = uuid.uuid4().hex[:8]
    owner, reviewer, outsider = [
        f"{role}_{suffix}" for role in ("owner", "peer", "other")
    ]
    password = "disposable local briefing test passphrase"
    for username in (owner, reviewer, outsider):
        security.signup(settings, username, password)

    def sign_in(target, username):
        target.goto(server.url + "/login")
        target.get_by_label("Username", exact=True).fill(username)
        target.get_by_label("Password", exact=True).fill(password)
        target.get_by_role("button", name="Log in", exact=True).click()
        expect(target.get_by_role("heading", name="Your member space")).to_be_visible()

    sign_in(page, owner)
    page.get_by_role("navigation", name="Main navigation").get_by_role(
        "link", name="Briefing desk", exact=True
    ).click()
    page.get_by_label("Meeting", exact=True).select_option("newark-meeting-900001")
    page.get_by_label("Reviewer username (optional)", exact=True).fill(reviewer)
    page.get_by_role("button", name="Create briefing", exact=True).click()
    expect(page).to_have_url(re.compile(r"/briefings/[a-f0-9-]+(?:\?.*)?$"))
    draft_url = page.url.split("?")[0]
    body = page.get_by_label("Briefing text", exact=True).input_value()
    assert "6:30 PM" in body and "Synthetic housing" in body
    title = "Synthetic team briefing"
    body += "\n\nAuthor check: keep this synthetic output as a draft."
    page.get_by_label("Briefing title", exact=True).fill(title)
    page.get_by_label("Briefing text", exact=True).fill(body)
    page.get_by_role("button", name="Save draft", exact=True).click()
    expect(page.get_by_label("Briefing text", exact=True)).to_have_value(body)
    page.reload()
    expect(page.get_by_label("Briefing title", exact=True)).to_have_value(title)
    expect(page.get_by_label("Briefing text", exact=True)).to_have_value(body)
    expect(page.locator("main")).to_contain_text("newark-meeting-900001-v1-001")
    expect(page.locator("main")).to_contain_text("newark-agenda-900002-v1-001")
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate(
            "document.documentElement.scrollWidth <= window.innerWidth"
        )

    for username in (reviewer, outsider):
        context = browser.new_context()
        try:
            teammate = context.new_page()
            sign_in(teammate, username)
            response = teammate.goto(draft_url)
            if username == reviewer:
                assert response.status == 200
                expect(teammate.locator("main")).to_contain_text(title)
                expect(teammate.get_by_role("button", name="Save draft")).to_have_count(
                    0
                )
                expect(teammate.locator("main")).to_contain_text(
                    "Author check: keep this synthetic output as a draft."
                )
                teammate.set_viewport_size({"width": 390, "height": 844})
                assert teammate.evaluate(
                    "document.documentElement.scrollWidth <= window.innerWidth"
                )
            else:
                assert response.status == 404
                assert title not in response.text()
        finally:
            context.close()


def _check_role_boundary(page, server, username):
    """The trusted CLI changes DB roles; an existing JWT never overrides the DB."""
    assert page.request.get(server.url + "/api/admin").status == 403
    page.goto(server.url + "/admin")
    expect(
        page.get_by_role("heading", name="Admin access required", exact=True)
    ).to_be_visible()
    for role, status in (("admin", 200), ("member", 403)):
        subprocess.run(
            [sys.executable, "studio.py", "user", "role", username, "--role", role],
            cwd=ROOT,
            env=server.environment,
            check=True,
            capture_output=True,
            text=True,
        )
        assert page.request.get(server.url + "/api/admin").status == status
        if role == "admin":
            page.goto(server.url + "/admin")
            expect(
                page.get_by_role("heading", name="Administration", exact=True)
            ).to_be_visible()


def test_live_weather_clock_and_saved_reading_refresh(page, server):
    """Controlled cache readings drive real animation, time, and failure handling."""
    path = Path(server.environment["CIVIC_DATABASE"]).with_name("civic-live.json")
    previous = path.read_bytes() if path.exists() else None
    external_requests, script_errors, csp_errors = [], [], []

    def local_resources_only(route):
        if not route.request.url.startswith(server.url + "/"):
            external_requests.append(route.request.url)
            route.abort()
        else:
            route.continue_()

    def console_message(message):
        text = message.text
        if "Content Security Policy" in text or "violates the following" in text:
            csp_errors.append(text)

    page.route("**/*", local_resources_only)
    page.on("pageerror", lambda error: script_errors.append(str(error)))
    page.on("console", console_message)

    def save_cache(value):
        temporary = path.with_suffix(".fixture.tmp")
        temporary.write_text(json.dumps(value), encoding="utf-8")
        temporary.replace(path)

    def weather_entry(code, daytime):
        instant = datetime.now(timezone.utc)
        stamp = instant.isoformat()
        today = instant.astimezone(ZoneInfo("America/New_York")).date()
        return {
            "payload": {
                "as_of": stamp,
                "source_updated_at": None,
                "source_url": "https://open-meteo.com/en/docs",
                "data": {
                    "current": {
                        "as_of": stamp,
                        "temperature_f": "42.0",
                        "apparent_temperature_f": "38.0",
                        "weather_code": code,
                        "is_day": daytime,
                        "wind_mph": "0",
                        "precipitation_in": "0",
                    },
                    "forecast": [
                        {
                            "date": (today + timedelta(days=index + 1)).isoformat(),
                            "condition": condition,
                            "scene": scene,
                            "high_f": "45.0",
                            "low_f": "31.0",
                            "rain_chance_pct": str(rain),
                        }
                        for index, (condition, scene, rain) in enumerate(
                            (
                                ("Overcast", "cloudy", 0),
                                ("Rain", "rain", 70),
                                ("Snow", "snow", 90),
                            )
                        )
                    ],
                },
            },
            "fetched_at": stamp,
            "last_attempt_at": stamp,
            "error_code": None,
        }

    values = {"schema_version": 1, "sources": {}}
    try:
        page.emulate_media(reduced_motion="no-preference")
        for code, daytime, scene, condition, moving_selector, property_name in (
            (0, True, "sunny", "Clear sky", ".sun-rays", "transform"),
            (3, True, "cloudy", "Overcast", ".sky-cloud-front", "transform"),
            (73, True, "snow", "Snow", ".sky-snow span", "transform"),
            (0, False, "clear-night", "Clear sky", ".sky-stars span", "opacity"),
            (63, True, "rain", "Rain", ".sky-rain span", "transform"),
        ):
            values["sources"]["weather"] = weather_entry(code, daytime)
            save_cache(values)
            if page.url == server.url + "/#civic-clock":
                page.reload()
            else:
                page.goto(server.url + "/#civic-clock")
            panel = page.locator("#civic-clock")
            expect(panel).to_have_attribute("data-weather-scene", scene)
            expect(panel).to_have_attribute("data-weather-current", "true")
            expect(panel.locator(".weather-condition-name")).to_have_text(condition)
            expect(panel.locator(".weather-temperature")).to_contain_text("42.0")
            expect(panel.locator(".forecast-rain").first).to_have_text(
                "Rain chance 0.0%"
            )
            moving = panel.locator(moving_selector).first
            expect(moving).to_be_visible()
            expect(moving).to_have_css("animation-play-state", "running")
            initial = moving.evaluate(
                "(element, name) => getComputedStyle(element).getPropertyValue(name)",
                property_name,
            )
            expect(moving).not_to_have_css(property_name, initial)
            if scene == "clear-night":
                expect(panel.locator(".sky-moon")).to_be_visible()
                expect(panel.locator(".sky-sun")).not_to_be_visible()

        second_hand = page.locator("[data-clock-second]")
        expect(second_hand).to_have_attribute("transform", re.compile(r"rotate\("))
        before = second_hand.get_attribute("transform")
        expect(second_hand).not_to_have_attribute("transform", before)

        page.emulate_media(reduced_motion="reduce")
        drops = page.locator("#civic-clock .sky-rain span").first
        expect(drops).to_have_css("animation-name", "none")
        expect(second_hand).not_to_be_visible()
        digital = page.locator("[data-newark-clock]")
        before = digital.get_attribute("datetime")
        expect(digital).not_to_have_attribute("datetime", before)
        page.emulate_media(reduced_motion="no-preference")

        # A new check fails: keep the exact saved weather and use the real partial.
        saved = values["sources"]["weather"]["payload"]
        values["sources"]["weather"].update(
            error_code="unavailable",
            last_attempt_at=datetime.now(timezone.utc).isoformat(),
        )
        save_cache(values)
        with page.expect_response(
            lambda response: response.url == server.url + "/live-dashboard"
        ) as updated:
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        assert updated.value.status == 200
        panel = page.locator("#civic-clock")
        expect(panel).to_have_attribute("data-weather-current", "false")
        expect(panel.locator(".weather-reading-label")).to_have_text(
            "Saved model conditions"
        )
        expect(panel.locator("[data-source-warning]")).to_contain_text("saved")
        expect(panel.locator(".weather-temperature")).to_contain_text(
            saved["data"]["current"]["temperature_f"]
        )
        expect(panel.locator(".weather-condition-name")).to_have_text("Rain")
        frozen = panel.locator(".sky-rain span").first
        expect(frozen).to_have_css("animation-play-state", "paused")
        transform = frozen.evaluate("element => getComputedStyle(element).transform")
        before = page.locator("[data-newark-clock]").get_attribute("datetime")
        expect(page.locator("[data-newark-clock]")).not_to_have_attribute(
            "datetime", before
        )
        expect(frozen).to_have_css("transform", transform)
        for width in (1440, 390):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
        assert not external_requests and not script_errors and not csp_errors
    finally:
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            temporary = path.with_suffix(".fixture.tmp")
            temporary.write_bytes(previous)
            temporary.replace(path)


def test_widget_conversation_continues_on_original_ask_page(page, server):
    """Use the real routes and browser cookie, including reload and explicit clear."""
    page.goto(server.url)
    page.get_by_role("button", name="Open Ask Newark", exact=True).click()
    field = page.get_by_label("What would you like to know?")
    field.fill("What is the next saved council meeting?")
    field.press("Enter")
    reply = page.locator(".chat-message.assistant .message-text")
    expect(page.locator(".message-mode")).to_have_count(1)
    expect(reply).to_have_count(1)
    answer = reply.inner_text()
    field.fill("Can you summarize your answer?")
    page.get_by_role("link", name="Full view", exact=True).click()
    expect(page).to_have_url(server.url + "/ask")
    expect(page.locator(".evidence-panel")).to_be_visible()
    expect(page.get_by_label("What would you like to know?")).to_have_value(
        "Can you summarize your answer?"
    )
    expect(reply).to_have_text(answer)
    cookie = next(c for c in page.context.cookies() if c["name"] == "newark-chat")
    assert cookie["httpOnly"] and re.fullmatch("[0-9a-f]{64}", cookie["value"])
    page.reload()
    expect(reply).to_have_text(answer)
    page.get_by_role("button", name="Clear conversation").click()
    expect(reply).to_have_count(0)
    page.goto(server.url)
    page.get_by_role("button", name="Open Ask Newark", exact=True).click()
    expect(field).to_have_value("")
    expect(reply).to_have_count(0)
