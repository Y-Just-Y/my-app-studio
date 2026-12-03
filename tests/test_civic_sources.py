"""Offline saved-source readers preserve citation gaps and expose no private data."""

from copy import deepcopy
import json

from fastapi.testclient import TestClient
import httpx
import pytest

from app import civic_ai, civic_assistant, civic_documents, civic_live, civic_sources
from app import civic_store, security
from app.main import create_app

PRIVATE = "source_reader_private_canary_1984"


@pytest.fixture(name="source_client")
def fixture_source_client(settings, monkeypatch, source_document, source_cache):
    """Seed disposable public records/cache; forbid every outbound model/provider."""
    monkeypatch.setenv("OPENAI_API_KEY", PRIVATE)
    monkeypatch.setenv("CENSUS_API_KEY", PRIVATE)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("A saved source reader attempted model or network work.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)
    for name in (
        "_request",
        "_http_request",
        "generate_response",
        "generate_answer",
        "embed_texts",
    ):
        monkeypatch.setattr(civic_ai, name, forbidden)
    monkeypatch.setattr(civic_live, "refresh", forbidden)
    application = create_app(settings)
    civic_store.upsert_documents(application.state.civic_database, [source_document])
    security.signup(
        settings, "private_reader_account", "disposable source reader passphrase"
    )
    cache = source_cache
    cache["sources"]["weather"]["private_extra"] = PRIVATE
    cache["sources"]["weather"]["payload"]["source_url"] = (
        "https://private.invalid/" + PRIVATE
    )
    cache["sources"]["weather"]["payload"]["data"]["private_extra"] = PRIVATE
    application.state.civic_database.with_name("civic-live.json").write_text(
        json.dumps(cache), encoding="utf-8"
    )
    with TestClient(application, base_url=settings.origin) as browser:
        yield browser


def _context(browser, topic, compare="none"):
    return civic_assistant.read_context(
        browser.app.state.civic_database,
        {
            "topic": topic,
            "query": "",
            "meeting_id": None,
            "compare_city": compare,
        },
    )["source_passages"][0]


def test_record_reader_reproduces_exact_current_passage(source_client):
    """A matching passage stays traceable to its current version and original."""
    source = civic_store.list_chunks(source_client.app.state.civic_database)[0]
    url = civic_sources.source_page_url(source)
    assert (
        url
        == "/sources/records/newark-meeting-71?version=1&chunk=newark-meeting-71-v1-001"
    )
    response = source_client.get(url)
    assert response.status_code == 200
    assert "data-citation-matched" in response.text
    assert "ORIGINAL_PASSAGE_MARKER" in response.text
    assert "Current saved version" in response.text
    assert 'href="https://webapi.legistar.com/v1/newark/events/71"' in response.text
    assert "No new AI summary" in response.text
    assert response.headers["cache-control"] == "no-store"


def test_changed_record_does_not_impersonate_deleted_citation(
    source_client, source_document
):
    """The old passage is unavailable after ETL replaces it with a new version."""
    database = source_client.app.state.civic_database
    old = civic_sources.source_page_url(civic_store.list_chunks(database)[0])
    changed = deepcopy(source_document)
    changed["text"] = "NEW_PASSAGE_MARKER: updated source evidence."
    civic_store.upsert_documents(database, [changed])
    response = source_client.get(old)
    assert response.status_code == 200
    assert "data-citation-unavailable" in response.text
    assert "Exact cited snapshot unavailable" in response.text
    assert "NEW_PASSAGE_MARKER" in response.text
    assert "ORIGINAL_PASSAGE_MARKER" not in response.text
    assert "data-citation-matched" not in response.text
    assert "newark-meeting-71-v2-001" in response.text


@pytest.mark.parametrize("query", ["version=99", "chunk=newark-meeting-71-v1-099"])
def test_missing_valid_record_reference_shows_explicit_gap(source_client, query):
    """Unknown valid versions/passages cannot silently become the current citation."""
    response = source_client.get("/sources/records/newark-meeting-71?" + query)
    assert response.status_code == 200
    assert "data-citation-unavailable" in response.text
    assert "current saved reading" in response.text


def test_hostile_source_fields_are_escaped_and_unknown_metadata_hidden(
    source_client, source_document
):
    """Saved source markup is inert and private metadata is never dumped."""
    document = deepcopy(source_document)
    document.update(
        title="<img src=x onerror=alert(1)>", text="<script>alert(2)</script>"
    )
    document["metadata"]["location"] = "<svg onload=alert(3)>"
    civic_store.upsert_documents(source_client.app.state.civic_database, [document])
    response = source_client.get("/sources/records/newark-meeting-71")
    assert response.status_code == 200
    assert "&lt;img src=x onerror=alert(1)&gt;" in response.text
    assert "&lt;script&gt;alert(2)&lt;/script&gt;" in response.text
    assert "&lt;svg onload=alert(3)&gt;" in response.text
    assert "<img src=x" not in response.text and "<script>alert(2)" not in response.text
    assert PRIVATE not in response.text
    assert "private_operator_note" not in response.text


def test_budget_reader_preserves_status_year_and_page(source_client, source_document):
    """Introduced status and a precise PDF page remain attached to the excerpt."""
    document = deepcopy(source_document)
    document.update(
        source_id=civic_documents.SUMMARY_SOURCE_ID,
        title="Controlled introduced budget extract",
        url=civic_documents.PDF_URL + "#page=1",
        text="Controlled 2026 introduced budget extract: 100 USD.",
        metadata={
            "kind": "budget",
            "year": 2026,
            "status": "introduced",
            "pdf_page": 1,
        },
    )
    civic_store.upsert_documents(source_client.app.state.civic_database, [document])
    response = source_client.get(civic_sources.source_page_url(document))
    assert response.status_code == 200
    assert "introduced" in response.text and "2026" in response.text
    assert "PDF page" in response.text and "#page=1" in response.text
    assert "does not establish adoption" in response.text


def test_meeting_profile_lists_only_its_selected_linked_item_statuses(
    source_client, source_document
):
    """A meeting page is a selected profile, never an invented complete agenda."""
    documents = []
    for identifier, event_id, file_number, title, status in (
        (401, 71, "26-0001", "Controlled street proposal", "Introduced"),
        (402, 71, "26-0002", "Controlled park proposal", "Held"),
        (999, 72, "26-0999", "UNRELATED_ITEM_CANARY", "Final"),
    ):
        document = deepcopy(source_document)
        document.update(
            source_id=f"newark-agenda-{identifier}",
            title=title,
            metadata={
                "kind": "agenda_item",
                "event_id": event_id,
                "matter_file": file_number,
                "matter_type": "Resolution",
                "matter_status": status,
            },
        )
        documents.append(document)
    civic_store.upsert_documents(source_client.app.state.civic_database, documents)
    overview = civic_sources.record_view(
        source_client.app.state.civic_database, "newark-meeting-71"
    )["overview"]
    for fact in (
        "2026-12-02",
        "12:30 PM",
        "Council Chamber",
        "Controlled street proposal",
        "Controlled park proposal",
    ):
        assert fact in overview
    assert "UNRELATED_ITEM_CANARY" not in overview
    assert "Introduced" not in overview and "Held" not in overview
    response = source_client.get("/meetings/newark-meeting-71")
    assert response.status_code == 200
    assert "data-meeting-profile" in response.text
    assert "Current meeting profile" in response.text
    assert "26-0001" in response.text and "26-0002" in response.text
    assert (
        "Controlled street proposal" in response.text and "Introduced" in response.text
    )
    assert "Controlled park proposal" in response.text and "Held" in response.text
    assert "UNRELATED_ITEM_CANARY" not in response.text
    assert "partial coverage" in response.text
    assert "Reported minutes status" in response.text
    assert "No verified video player is saved" in response.text
    assert "/sources/records/newark-agenda-401?version=1" in response.text
    assert source_client.get("/meetings/newark-agenda-401").status_code == 404


@pytest.mark.parametrize("identifier", list(civic_live.MANIFEST))
def test_manifest_feed_readers_are_free_allowlisted_saved_reads(
    source_client, identifier
):
    """A page visit cannot contact a provider or publish arbitrary cache fields."""
    database = source_client.app.state.civic_database
    cache = database.with_name("civic-live.json")
    original = cache.read_bytes()
    response = source_client.get(civic_sources.source_page_url(identifier))
    assert response.status_code == 200
    assert civic_live.MANIFEST[identifier][2] in response.text
    assert PRIVATE not in response.text and "private.invalid" not in response.text
    assert "private_reader_account" not in response.text
    assert str(database) not in response.text
    assert cache.read_bytes() == original


@pytest.mark.parametrize("compare", civic_assistant.COMPARISONS)
def test_census_reference_recognizes_each_real_comparison_variant(
    source_client, compare
):
    """Reference hashes match the actual assistant evidence, including comparisons."""
    citation = _context(source_client, "statistics", compare)
    response = source_client.get(civic_sources.source_page_url(citation))
    assert response.status_code == 200
    assert "data-citation-matched" in response.text
    assert citation["chunk_id"] in response.text
    assert "90% margin of error" in response.text
    assert "1.1 percentage points" in response.text
    assert "inflation-adjusted USD" in response.text


@pytest.mark.parametrize(
    "identifier,topic", [("weather", "weather"), ("census", "statistics")]
)
def test_changed_live_cache_warns_instead_of_recreating_old_reference(
    source_client, identifier, topic
):
    """A data change removes a matching citation even if its identifier is stable."""
    citation = _context(source_client, topic)
    url = civic_sources.source_page_url(citation)
    assert "data-citation-matched" in source_client.get(url).text
    cache = source_client.app.state.civic_database.with_name("civic-live.json")
    saved = json.loads(cache.read_text())
    data = saved["sources"][identifier]["payload"]["data"]
    if identifier == "weather":
        data["current"]["temperature_f"] = "75.2"
    else:
        data["cities"][0]["population"]["estimate"] = "300101"
    cache.write_text(json.dumps(saved))
    response = source_client.get(url)
    assert "data-citation-unavailable" in response.text
    assert "data-citation-matched" not in response.text
    assert "data-source-passage" not in response.text


def test_weather_reference_tracks_freshness_state_too(source_client):
    """A failed check changes the evidence status even with unchanged measurements."""
    url = civic_sources.source_page_url(_context(source_client, "weather"))
    cache = source_client.app.state.civic_database.with_name("civic-live.json")
    saved = json.loads(cache.read_text())
    saved["sources"]["weather"]["error_code"] = "unavailable"
    cache.write_text(json.dumps(saved))
    response = source_client.get(url)
    assert "data-citation-unavailable" in response.text
    assert "Successful check overdue" in response.text


@pytest.mark.parametrize(
    "path,status",
    [
        ("/sources/records/not-imported", 404),
        ("/sources/records/newark-meeting-71?version=0", 422),
        ("/sources/records/newark-meeting-71?version=1&version=2", 422),
        ("/sources/records/newark-meeting-71?chunk=newark-meeting-72-v1-001", 422),
        ("/sources/records/newark-meeting-71?chunk=javascript:alert(1)", 422),
        ("/sources/records/newark-meeting-71?url=https://private.invalid", 422),
        ("/sources/feeds/not-a-provider", 404),
        ("/sources/feeds/weather?reference=live-newark-weather-bad", 422),
        ("/sources/feeds/treasury?reference=live-newark-weather-0123456789ab", 422),
        ("/sources/feeds/weather?url=https://private.invalid", 422),
    ],
)
def test_reader_rejects_unknown_or_malformed_selection(source_client, path, status):
    """Selections are identifiers, not arbitrary addresses, redirects or SQL."""
    response = source_client.get(path, follow_redirects=False)
    assert response.status_code == status
    assert "location" not in response.headers
    assert PRIVATE not in response.text


@pytest.mark.parametrize(
    "change",
    [
        {"source_id": "../private"},
        {"source_id": ".."},
        {"version": True},
        {"url": "javascript:alert(1)"},
        {"url": "https://www.newarknj.gov.evil.invalid/"},
        {"url": "https://private@www.newarknj.gov/"},
        {"url": "https://www.newarknj.gov:8443/"},
        {"chunk_id": "newark-meeting-99-v1-001"},
        {"identifier": []},
    ],
)
def test_source_link_builder_does_not_trust_arbitrary_public_fields(
    change, source_document
):
    """Invalid data cannot manufacture an external or traversal navigation link."""
    document = deepcopy(source_document)
    document.update(change)
    assert civic_sources.source_page_url(document) is None


def test_unknown_record_read_does_not_create_database_or_parent(tmp_path):
    """Even the missing-storage case remains a strictly read-only operation."""
    path = tmp_path / "not-created" / "civic.sqlite3"
    assert civic_sources.record_view(path, "newark-meeting-71") is None
    assert not path.parent.exists()


def test_budget_card_source_url_uses_same_official_internal_reader_boundary():
    """The public budget snapshot uses source_url rather than the chunk's url key."""
    card = {
        "source_id": civic_documents.SUMMARY_SOURCE_ID,
        "version": 2,
        "source_url": civic_documents.PDF_URL + "#page=1",
    }
    assert civic_sources.source_page_url(card) == (
        "/sources/records/" + civic_documents.SUMMARY_SOURCE_ID + "?version=2"
    )
    card["source_url"] = "https://private.invalid/budget"
    assert civic_sources.source_page_url(card) is None


def test_source_readers_offer_no_post_mutation(source_client):
    """The free reader is not another import, model or publication entry point."""
    for path in ("/sources/records/newark-meeting-71", "/sources/feeds/weather"):
        assert source_client.post(path, json={"refresh": True}).status_code == 405
