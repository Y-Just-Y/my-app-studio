"""Exercise dated meeting retrieval from the mobile widget to the full desktop view."""

from pathlib import Path

import pytest
from playwright.sync_api import expect

from app import civic_store
from test_browser import server

pytestmark = pytest.mark.e2e


def test_numeric_date_switches_profile_and_preserves_graph_evidence_in_full_view(
    page, server
):
    """Exercise the reported wording from an unrelated meeting's widget."""
    documents = []
    for identifier, kind, event, day, title in (
        ("newark-meeting-8801", "meeting", 8801, "2026-12-01", "Earlier meeting"),
        ("newark-meeting-8802", "meeting", 8802, "2026-12-02", "December 2 meeting"),
        ("newark-agenda-8803", "agenda_item", 8802, "2026-12-02", "Park repairs"),
        ("newark-agenda-8804", "agenda_item", 8802, "2026-12-01", "Other date"),
        ("newark-agenda-8805", "agenda_item", 8802, "2026-12-02", "Bridge lighting"),
    ):
        documents.append(
            {
                "source_id": identifier,
                "title": title,
                "heading": title,
                "url": f"https://webapi.legistar.com/v1/newark/events/{event}",
                "text": f"{title}. Synthetic council record for {day}.",
                "fetched_at": "2026-12-04T12:00:00Z",
                "metadata": {"kind": kind, "event_id": event, "meeting_date": day},
            }
        )
    civic_store.upsert_documents(Path(server.environment["CIVIC_DATABASE"]), documents)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(server.url + "/meetings/newark-meeting-8801")
    page.get_by_role("button", name="Open Ask Newark", exact=True).click()
    context = page.locator("[data-meeting-context-link]")
    expect(context).to_have_attribute("href", "/meetings/newark-meeting-8801")
    field = page.get_by_label("What would you like to know?")
    field.fill("what 12/2/26 meeting about")
    with page.expect_response(server.url + "/api/civic/chat") as reply:
        field.press("Enter")
    saved = reply.value.json()
    assert saved["model"] is None and saved["mode"] == "source_search"
    assert saved["retrieval"] == "relationship_graph"
    assert set(saved["citation_ids"]) == {
        "newark-meeting-8802-v1-001",
        "newark-agenda-8803-v1-001",
        "newark-agenda-8805-v1-001",
    }
    expect(context).to_have_attribute("href", "/meetings/newark-meeting-8802")
    page.get_by_role("link", name="Full view", exact=True).click()
    page.set_viewport_size({"width": 1280, "height": 900})
    reply_text = page.locator(".chat-message.assistant .message-text")
    expect(reply_text).to_contain_text("The saved agenda for December 2, 2026")
    expect(reply_text).to_contain_text("Park repairs")
    expect(context).to_have_attribute("href", "/meetings/newark-meeting-8802")
    page.get_by_role("button", name="Click to show evidence").click()
    page.get_by_text("Show 2 more sources", exact=True).click()
    expect(
        page.locator('.citation-list a[href*="newark-agenda-8803"]').first
    ).to_be_visible()
    field.fill("Can you summarize that?")
    with page.expect_response(server.url + "/api/civic/chat") as summary:
        field.press("Enter")
    brief = summary.value.json()
    assert brief["retrieval"] == "previous_answer"
    assert brief["model"] is None
    assert brief["citation_ids"] == saved["citation_ids"]
    expect(reply_text.last).to_contain_text("Park repairs")
    expect(reply_text.last).to_contain_text("Bridge lighting")
    expect(reply_text.last).to_contain_text("does not confirm")
    field.fill("What about park repairs?")
    with page.expect_response(server.url + "/api/civic/chat") as topic:
        field.press("Enter")
    assert topic.value.json()["citation_ids"] == ["newark-agenda-8803-v1-001"]
    expect(reply_text.last).to_contain_text("Park repairs")
    field.fill("Did the council approve the park repairs at that meeting?")
    with page.expect_response(server.url + "/api/civic/chat") as outcome:
        field.press("Enter")
    assert outcome.value.status == 200
    gap = outcome.value.json()
    assert gap["insufficient_evidence"] and not gap["citation_ids"]
    expect(reply_text.last).to_contain_text("do not verify")
