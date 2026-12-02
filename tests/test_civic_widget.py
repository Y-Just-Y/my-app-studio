"""Actual route rendering keeps one chat controller and cannot spend AI allowance."""

import sqlite3

import pytest

from app import civic_ai, security


def _usage_counts(database):
    with sqlite3.connect(database.with_name("civic-limits.sqlite3")) as connection:
        return tuple(
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("ai_usage_requests", "ai_usage_calls")
        )


@pytest.mark.parametrize(
    "path", ["/", "/briefings", "/research", "/login", "/sources/feeds/weather"]
)
def test_civic_page_has_closed_widget_without_ai_work(client, monkeypatch, path):
    """Real public templates share one inert, free-by-default chat panel."""

    def forbidden(*_args, **_kwargs):
        pytest.fail("Rendering a page must never call an AI provider")

    monkeypatch.setattr(civic_ai, "generate_response", forbidden)
    monkeypatch.setattr(civic_ai, "embed_texts", forbidden)
    database = client.app.state.civic_database
    before = _usage_counts(database)
    response = client.get(path)
    assert response.status_code == 200
    assert response.text.count("data-civic-widget>") == 1
    assert response.text.count("data-civic-chat") == 1
    assert 'data-widget-dialog role="dialog"' in response.text
    assert 'tabindex="-1" hidden' in response.text
    assert '<option value="search" selected>Answer from saved records' in response.text
    assert response.text.count("/static/civic.js?v=") == 1
    assert response.text.index("/static/civic-sources.js?v=") < response.text.index(
        "/static/civic.js?v="
    )
    assert _usage_counts(database) == before == (0, 0)


def test_full_chat_has_one_controller_and_member_page_uses_read_only_allowance(
    client, settings, monkeypatch
):
    """Loading authenticated UI reserves no request and /ask excludes the widget."""
    monkeypatch.setenv("OPENAI_API_KEY", "offline-widget-fixture-key")
    client.app.state.civic_allow_ai = True
    security.signup(settings, "widget_member", "a disposable widget fixture passphrase")
    token = client.get("/api/csrf").json()["csrf_token"]
    login = client.post(
        "/api/login",
        json={
            "username": "widget_member",
            "password": "a disposable widget fixture passphrase",
        },
        headers={"X-CSRF-Token": token},
    )
    assert login.status_code == 200
    database = client.app.state.civic_database
    before = _usage_counts(database)
    member = client.get("/dashboard")
    assert member.status_code == 200
    assert 'data-ai-authenticated="true"' in member.text
    assert 'data-ai-state="available"' in member.text
    full = client.get("/ask")
    assert full.status_code == 200
    assert "data-civic-widget" not in full.text
    assert full.text.count("data-civic-chat") == 1
    assert full.text.count("/static/civic.js?v=") == 1
    assert _usage_counts(database) == before == (0, 0)
