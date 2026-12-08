"""Actual isolated review/publication journey; no human review or AI usage is claimed."""

from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit
import uuid

import pytest
from playwright.sync_api import expect

from app import civic_store, security
from app.settings import Settings
from test_browser import server  # Reuse the existing isolated server fixture.

pytestmark = pytest.mark.e2e


def _meeting():
    return {
        "source_id": "newark-meeting-910001",
        "title": "Controlled review fixture meeting",
        "url": "https://webapi.legistar.com/v1/newark/events/910001",
        "heading": "Controlled scheduled meeting fixture",
        "text": "This isolated fixture schedules a Newark council meeting for "
        "December 3, 2026 at 6:30 PM in the Council Chamber. "
        "It does not establish occurrence or passage.",
        "fetched_at": "2026-12-01T12:00:00+00:00",
        "metadata": {
            "kind": "meeting",
            "event_id": 910001,
            "meeting_date": "2026-12-03",
            "meeting_date_display": "December 3, 2026",
            "meeting_time": "6:30 PM",
            "location": "Council Chamber",
            "agenda_status": "Final",
        },
    }


def _login(page, server, username, password):
    page.goto(server.url + "/login")
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page.get_by_role("heading", name="Your member space")).to_be_visible()


def _state(page, state):
    expect(page.locator("[data-briefing-status]")).to_have_attribute(
        "data-briefing-status", state
    )


def _paid_rows(server, identifiers):
    path = Path(server.environment["CIVIC_DATABASE"]).with_name("civic-limits.sqlite3")
    if not path.exists():
        return 0
    with sqlite3.connect(path) as connection:
        if not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name='ai_usage_requests'"
        ).fetchone():
            return 0
        return connection.execute(
            "SELECT COUNT(*) FROM ai_usage_requests WHERE account_id IN (?,?)",
            identifiers,
        ).fetchone()[0]


@pytest.mark.parametrize(
    ("width", "scheme", "motion"),
    ((390, "dark", "reduce"), (1280, "light", "no-preference")),
)
def test_desk_matches_homepage_theme_and_opens_meeting(
    page, server, width, scheme, motion
):
    """The desk shares Civic colors, respects motion settings and opens a real profile."""
    document = _meeting()
    civic_store.upsert_documents(Path(server.environment["CIVIC_DATABASE"]), [document])
    page.set_viewport_size({"width": width, "height": 850})
    page.emulate_media(color_scheme=scheme, reduced_motion=motion)
    page.goto(server.url + "/")
    background = page.locator("body").evaluate(
        "el => getComputedStyle(el).backgroundColor"
    )
    page.get_by_role("navigation", name="Main navigation").get_by_role(
        "link", name="Briefing desk"
    ).click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Briefing desk")
    expect(page.locator("html")).to_have_css("color-scheme", scheme)
    expect(page.locator("body")).to_have_css("background-color", background)
    expect(page.locator(".briefings-heading")).to_have_css(
        "animation-name", "none" if motion == "reduce" else "civic-enter"
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    expect(page.get_by_role("link", name="Browse meetings")).to_have_attribute(
        "href", "#briefing-meetings"
    )
    profile = page.get_by_role("link", name="Open meeting profile")
    expect(profile).to_have_attribute("href", re.compile(document["source_id"]))
    profile.click()
    expect(page.get_by_role("heading", level=1)).to_contain_text("fixture meeting")
    page.go_back()
    page.get_by_role("link", name="Browse published briefings").click()
    expect(page.locator("html")).to_have_css("color-scheme", scheme)
    expect(page.get_by_role("heading", level=1)).to_contain_text("Published briefings")


def test_source_briefing_review_publish_conflict_and_edit_withdrawal(
    page, browser, server
):
    """Separate fixture accounts review; publication is explicit and private notes stay private."""
    document = _meeting()
    civic_path = Path(server.environment["CIVIC_DATABASE"])
    civic_store.upsert_documents(civic_path, [document])
    settings = Settings(
        mode="development",
        origin=server.url,
        database=Path(server.environment["APP_DATABASE"]),
        secret=server.environment["APP_SECRET"],
    )
    suffix = uuid.uuid4().hex[:8]
    owner, reviewer = "reviewowner_" + suffix, "reviewpeer_" + suffix
    password = "disposable workflow browser test passphrase"
    identities = [
        security.signup(settings, username, password) for username in (owner, reviewer)
    ]
    reviewer_context = browser.new_context()
    public_context = browser.new_context()
    reviewer_page = reviewer_context.new_page()
    public_page = public_context.new_page()
    external, ai_posts, page_errors, csp_errors = [], [], [], []

    def track(request):
        if not request.url.startswith(server.url + "/"):
            external.append(request.url)
        path = urlsplit(request.url).path
        if request.method == "POST" and (
            path == "/api/civic/chat"
            or re.fullmatch(r"/api/civic/meetings/[^/]+/summary", path)
        ):
            ai_posts.append(path)

    for target in (page, reviewer_page, public_page):
        target.on("request", track)
        target.on("pageerror", lambda error: page_errors.append(str(error)))
        target.on(
            "console",
            lambda entry: (
                csp_errors.append(entry.text)
                if "Content Security Policy" in entry.text
                else None
            ),
        )
    try:
        _login(page, server, owner, password)
        _login(reviewer_page, server, reviewer, password)
        page.goto(server.url + "/briefings")
        expect(page.get_by_label("Draft method", exact=True)).to_have_value("source")
        page.get_by_label("Meeting", exact=True).select_option(document["source_id"])
        page.get_by_label("Reviewer username (optional)", exact=True).fill(reviewer)
        page.get_by_role("button", name="Create briefing", exact=True).click()
        expect(page).to_have_url(re.compile(r"/briefings/[a-f0-9-]+$"))
        draft_url = page.url
        draft_id = draft_url.rsplit("/", 1)[1]
        title = "Controlled reviewed briefing " + suffix
        body = (
            "Controlled fixture: the meeting is scheduled, not proven to have occurred.\n"
            '<img src="x" onerror="window.briefingInjected=true">\n'
            "Evidence: newark-meeting-910001-v1-001"
        )
        page.get_by_label("Briefing title", exact=True).fill(title)
        page.get_by_label("Briefing text", exact=True).fill(body)
        page.get_by_role("button", name="Save draft", exact=True).click()
        _state(page, "draft")
        public_page.goto(server.url + "/briefings/published")
        expect(
            public_page.get_by_role("heading", name=title, exact=True)
        ).to_have_count(0)
        page.get_by_role("button", name="Send for review", exact=True).click()
        _state(page, "in_review")

        reviewer_page.goto(draft_url)
        expect(reviewer_page.get_by_label("Briefing text", exact=True)).to_have_count(0)
        expect(reviewer_page.locator(".briefings-body")).to_contain_text(body)
        correction = "Controlled fixture review: clarify the scheduled-status wording."
        reviewer_page.get_by_label("Private review note (optional)").fill(correction)
        reviewer_page.get_by_role("button", name="Request changes", exact=True).click()
        _state(reviewer_page, "changes_requested")
        page.goto(draft_url)
        expect(page.locator(".briefings-private-note")).to_contain_text(correction)
        page.get_by_label("Briefing text", exact=True).fill(
            body + "\nSelected record only."
        )
        page.get_by_role("button", name="Save draft", exact=True).click()
        page.get_by_role("button", name="Send for review", exact=True).click()
        _state(page, "in_review")

        reviewer_page.goto(draft_url)
        private_note = "Private fixture note " + suffix + " <script>not public</script>"
        reviewer_page.get_by_label("Private review note (optional)").fill(private_note)
        reviewer_page.get_by_label(
            "I checked this saved wording and its claims against the source passages below."
        ).check()
        # The owner changes/resubmits while the reviewer still has an older form.
        final_body = body + "\nSelected saved evidence; no complete voting history."
        page.get_by_label("Briefing text", exact=True).fill(final_body)
        page.get_by_role("button", name="Save draft", exact=True).click()
        page.get_by_role("button", name="Send for review", exact=True).click()
        with reviewer_page.expect_response(
            lambda response: response.request.method == "POST"
            and response.url.endswith("/workflow")
        ) as rejected:
            reviewer_page.get_by_role(
                "button", name="Approve saved briefing", exact=True
            ).click()
        assert rejected.value.status == 409
        expect(
            reviewer_page.get_by_label("Private review note (optional)")
        ).to_have_value(private_note)
        expect(
            reviewer_page.get_by_role(
                "button", name="Approve saved briefing", exact=True
            )
        ).to_be_disabled()
        reviewer_page.get_by_role(
            "link", name="Reload current briefing", exact=True
        ).click()
        reviewer_page.get_by_label("Private review note (optional)").fill(private_note)
        reviewer_page.get_by_label("Private review note (optional)").focus()
        reviewer_page.keyboard.press("Tab")
        checked = reviewer_page.get_by_label(
            "I checked this saved wording and its claims against the source passages below."
        )
        expect(checked).to_be_focused()
        assert checked.evaluate("node => getComputedStyle(node).outlineStyle") != "none"
        reviewer_page.keyboard.press("Space")
        reviewer_page.keyboard.press("Tab")
        expect(
            reviewer_page.get_by_role(
                "button", name="Approve saved briefing", exact=True
            )
        ).to_be_focused()
        reviewer_page.keyboard.press("Enter")
        _state(reviewer_page, "approved")

        public_page.reload()
        expect(
            public_page.get_by_role("heading", name=title, exact=True)
        ).to_have_count(0)
        page.goto(draft_url)
        expect(page.get_by_role("link", name="View published briefing")).to_have_count(
            0
        )
        page.get_by_label(
            "I want to make this reviewed briefing and its saved sources public."
        ).check()
        page.get_by_role("button", name="Publish briefing", exact=True).click()
        _state(page, "published")
        public_href = page.get_by_role(
            "link", name="View published briefing", exact=True
        ).get_attribute("href")
        assert public_href.startswith("/briefings/published/")
        assert draft_id not in public_href
        expect(
            page.get_by_role("button", name="Withdraw public briefing", exact=True)
        ).to_be_visible()
        listing = public_page.goto(server.url + "/briefings/published")
        expect(
            public_page.get_by_role("heading", name=title, exact=True)
        ).to_be_visible()
        expect(
            public_page.get_by_role(
                "link", name="Read briefing and sources", exact=True
            )
        ).to_have_attribute("href", public_href)
        for private in (owner, reviewer, draft_id, private_note):
            assert private not in listing.text()
        response = public_page.goto(server.url + public_href)
        assert response.status == 200
        expect(public_page.locator("[data-published-briefing-text]")).to_have_text(
            final_body
        )
        public_html = response.text()
        for private in (
            owner,
            reviewer,
            draft_id,
            private_note,
            identities[0]["id"],
            identities[1]["id"],
        ):
            assert private not in public_html
        assert public_page.locator('input[name="csrf_token"]').count() == 0
        assert public_page.locator("main img, main script").count() == 0
        assert public_page.evaluate("window.briefingInjected === undefined")
        expect(public_page.locator("main")).to_contain_text(
            "newark-meeting-910001-v1-001"
        )
        for target in (page, reviewer_page, public_page):
            target.set_viewport_size({"width": 390, "height": 844})
            assert target.evaluate("document.documentElement.scrollWidth <= innerWidth")

        # Later source updates leave the published snapshot visible with a warning.
        document["text"] += " Updated controlled source wording."
        document["fetched_at"] = "2026-12-02T12:00:00+00:00"
        civic_store.upsert_documents(civic_path, [document])
        public_page.reload()
        expect(public_page.locator("[data-public-source-warning]")).to_contain_text(
            "Source records have changed"
        )
        expect(public_page.locator("[data-published-briefing-text]")).to_have_text(
            final_body
        )
        page.goto(draft_url)
        page.get_by_label("Briefing text", exact=True).fill(
            final_body + "\nOwner revision."
        )
        page.get_by_role("button", name="Save draft", exact=True).click()
        _state(page, "draft")
        withdrawn = public_page.goto(server.url + public_href)
        assert withdrawn.status == 404
        assert title not in withdrawn.text()
        public_page.goto(server.url + "/briefings/published")
        expect(
            public_page.get_by_role("heading", name=title, exact=True)
        ).to_have_count(0)
        assert not external
        assert not ai_posts
        assert not page_errors
        assert not csp_errors
        assert _paid_rows(server, tuple(row["id"] for row in identities)) == 0
    finally:
        reviewer_context.close()
        public_context.close()
