"""Public portfolio cases preserve attribution, evidence links and contact privacy."""

from html.parser import HTMLParser
import re
from urllib.parse import urlsplit

import pytest

from app import civic_ai, civic_live
from app.assets import STATIC_ROOT

INTRODUCTION = (
    "I’m Derrick, an IT student at NJIT focused on cloud systems, Linux and "
    "networking. I’m developing practical experience through projects in RAG, "
    "Docker, CI/CD and server configuration."
)


def test_case_images_use_the_existing_personal_host_namespace_only(client):
    """Same-origin images work without opening unrelated static or private files."""
    body = client.get("/portfolio").text + client.get("/portfolio/projects/rag").text
    for name, media in (
        ("portfolio-civic-context.jpg", "image/jpeg"),
        ("portfolio-civic-answer.jpg", "image/jpeg"),
        ("portfolio-asteri-hero.jpg", "image/jpeg"),
        ("newark-city-hall-small.webp", "image/webp"),
        ("logo.svg", "image/svg+xml"),
    ):
        assert f'src="/portfolio/static/{name}?v=' in body
        image = client.get("/portfolio/static/" + name)
        assert image.status_code == 200
        assert image.headers["content-type"] == media
        assert image.content == (STATIC_ROOT / name).read_bytes()
    for name in ("civic.js", "portfolio.css", "development-secret", "unknown.jpg"):
        assert client.get("/portfolio/static/" + name).status_code == 404
    assert (
        client.get("/portfolio/static/%2e%2e%2fruntime%2fstudio.sqlite3").status_code
        == 404
    )


class PageLinks(HTMLParser):
    """Inspect real rendered anchor destinations without contacting external sites."""

    def __init__(self):
        super().__init__()
        self.identifiers = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            self.identifiers.append(attributes["id"])
        if tag == "a" and "href" in attributes:
            self.links.append(attributes["href"])


@pytest.mark.parametrize(
    "path",
    [
        "/portfolio",
        "/portfolio/projects/rag",
        "/portfolio/projects/group",
        "/portfolio/projects/asteri",
    ],
)
def test_portfolio_pages_are_public_readonly_and_keep_valid_local_anchors(
    client, monkeypatch, path
):
    """Public case reads keep CSP, safe links and only the approved contact."""

    def forbidden(*_args, **_kwargs):
        raise AssertionError(
            "Public portfolio pages must not request AI or refresh sources."
        )

    monkeypatch.setattr(civic_ai, "_request", forbidden)
    monkeypatch.setattr(civic_live, "refresh", forbidden)
    response = client.get(path)
    assert response.status_code == 200
    assert "script-src 'self'" in response.headers["content-security-policy"]
    addresses = set(
        re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", response.text)
    )
    assert addresses == ({"dfp@njit.edu"} if path == "/portfolio" else set())
    page = PageLinks()
    page.feed(response.text)
    assert len(page.identifiers) == len(set(page.identifiers))
    for href in page.links:
        address = urlsplit(href)
        assert address.scheme in {"", "https", "mailto"}
        if address.scheme == "mailto":
            assert href == "mailto:dfp@njit.edu"
        if not address.path and address.fragment:
            assert address.fragment in page.identifiers
    assert "/portfolio#contact" in page.links


def test_home_links_real_cases_and_profile_without_rewriting_approved_intro(client):
    """New case links/contact coexist with the unchanged approved introduction."""
    response = client.get("/portfolio")
    assert INTRODUCTION in response.text
    for destination in (
        "/portfolio/projects/rag",
        "/portfolio/projects/group",
        "/portfolio/projects/asteri",
    ):
        assert f'href="{destination}"' in response.text
    assert "Group project case study" not in response.text
    assert "A separate case study will be added" not in response.text
    assert 'id="contact"' in response.text
    assert "View GitHub profile" in response.text
    assert 'href="mailto:dfp@njit.edu"' in response.text
    assert (
        'href="https://www.linkedin.com/in/derrick-parker-032968354/"' in response.text
    )
    assert "Email Derrick · dfp@njit.edu" in response.text
    assert 'href="https://github.com/Y-Just-Y"' in response.text
    asteri = client.get("/portfolio/projects/asteri")
    assert asteri.status_code == 200
    assert "Recorded October 9, 2026" in asteri.text
    assert "the release was not rerun for the page" in asteri.text
    assert "I owned LWDGY ASTERI end to end" in asteri.text
    assert 'href="https://lwdgyasteri.com/"' in asteri.text
    assert "Public launch coming soon" not in asteri.text
    assert (
        'href="https://civic.lwdgyasteri.com/"'
        in client.get("/portfolio/projects/rag").text
    )


def test_old_store_bot_link_points_to_the_asteri_section(client):
    """Existing bookmarks continue to lead to the embedded Store Bot note."""
    old_url = "/portfolio/projects/store-bot"
    home = client.get("/portfolio").text
    assert old_url not in home and "LWDGY Store Bot" not in home
    response = client.get(old_url, follow_redirects=False)
    assert response.status_code == 308
    target = urlsplit(response.headers["location"])
    assert (
        target.path == "/portfolio/projects/asteri" and target.fragment == "store-bot"
    )
    asteri = client.get(target.path)
    assert asteri.status_code == 200
    assert 'id="store-bot"' in asteri.text
    assert "LWDGY Store Bot" in asteri.text and "In development" in asteri.text


def test_group_case_distinguishes_ai_work_human_evidence_and_release_contract(client):
    """Public prose distinguishes engineering assistance from human contribution."""
    body = client.get("/portfolio/projects/group").text
    assert "AI agents assisted" in body
    assert "Human implementation contributions" in body
    assert "remain pending in the project record" in body
    assert "Only the owner may publish the current approved revision" in body
    assert "Stale evidence blocks publication" in body
    for destination in (
        "https://civic.lwdgyasteri.com/briefings",
        "https://civic.lwdgyasteri.com/briefings/published",
        "https://civic.lwdgyasteri.com/group-plan#checked-release",
        "https://github.com/Y-Just-Y/my-app-studio/issues/17",
    ):
        assert f'href="{destination}"' in body
    assert "codex/civic-checked-release/docs/checked-release.md" in body


def test_rag_case_links_a_dated_trace_and_separates_keyword_vector_coverage(client):
    """The RAG case explains observed evidence without implying a fresh trial."""
    body = client.get("/portfolio/projects/rag").text
    for term in (
        "SQLite FTS5",
        "sqlite-vec",
        "real OpenAI embeddings",
        "newark-meeting-302235-v1-001",
    ):
        assert term in body
    assert "November 30 AI browser check" in body
    assert "labeled hybrid retrieval" in body
    assert "while vector indexing is pending" in body
    assert "not a new trial of the current release" in body
    assert "checks/build-2026-11-30.json" in body
    assert "#checked-release-rag" in body
