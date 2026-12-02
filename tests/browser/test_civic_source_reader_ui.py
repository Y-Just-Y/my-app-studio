"""Real Chromium reads locally delivered source pages without upstream access."""

from urllib.parse import urlsplit

from playwright.sync_api import expect
import pytest

from app import civic_store

pytestmark = pytest.mark.e2e


def _open_reader(page, client, path):
    origin = str(client.base_url).rstrip("/")
    expected_origin = urlsplit(origin)
    client.app.state.live_reload = False

    def local_page(route):
        url = urlsplit(route.request.url)
        assert (url.scheme, url.netloc) == (
            expected_origin.scheme,
            expected_origin.netloc,
        )
        assert route.request.method == "GET"
        selection = url.path + ("?" + url.query if url.query else "")
        saved = client.get(selection)
        route.fulfill(
            status=saved.status_code,
            body=saved.content,
            content_type=saved.headers.get("content-type", "text/plain"),
            headers={
                "Content-Security-Policy": saved.headers.get(
                    "content-security-policy", ""
                )
            },
        )

    page.route("**/*", local_page)
    page.goto(origin + path)


def test_source_reader_evidence_and_provenance_fit_desktop_and_390px(
    page, client, source_document
):
    """The citation and keyboard-reachable original stay legible at both sizes."""
    civic_store.upsert_documents(client.app.state.civic_database, [source_document])
    _open_reader(
        page,
        client,
        "/sources/records/newark-meeting-71?version=1&chunk=newark-meeting-71-v1-001",
    )
    expect(page.locator("[data-citation-matched]")).to_be_visible()
    expect(page.locator("[data-meeting-profile]")).to_be_visible()
    expect(page.locator("[data-source-passage]")).to_contain_text(
        "ORIGINAL_PASSAGE_MARKER"
    )
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        size = page.locator(".source-passage-text").evaluate(
            "element => parseFloat(getComputedStyle(element).fontSize)"
        )
        assert size >= 16
    page.goto(page.url)
    original = page.get_by_role("link", name="Open the original official record")
    for _ in range(24):
        page.keyboard.press("Tab")
        if original.evaluate("element => element === document.activeElement"):
            break
    expect(original).to_be_focused()
    expect(original).to_have_attribute(
        "href", "https://webapi.legistar.com/v1/newark/events/71"
    )


def test_old_citation_stays_a_visible_gap_in_real_browser(
    page, client, source_document
):
    """A changed record shows current text and warns about the lost snapshot."""
    document = source_document
    database = client.app.state.civic_database
    civic_store.upsert_documents(database, [document])
    document["text"] = "NEW_READER_EVIDENCE: this is the replacement source version."
    civic_store.upsert_documents(database, [document])
    page.set_viewport_size({"width": 390, "height": 844})
    _open_reader(
        page,
        client,
        "/sources/records/newark-meeting-71?version=1&chunk=newark-meeting-71-v1-001",
    )
    expect(page.locator("[data-citation-unavailable]")).to_be_visible()
    expect(page.locator("[data-source-passage]")).to_contain_text("NEW_READER_EVIDENCE")
    expect(page.locator("[data-source-passage]")).not_to_contain_text(
        "ORIGINAL_PASSAGE_MARKER"
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
