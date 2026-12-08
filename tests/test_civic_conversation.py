"""Cookie history is private, bounded and contains server-authored answers only."""

from contextlib import closing
import json
import re
import sqlite3

from fastapi.testclient import TestClient

from app import civic_conversation, civic_store, security
from app.main import create_app


def _saved(client, page="/ask"):
    response = client.get(page)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    script = re.search(
        r'<script type="application/json" data-conversation-state>(.*?)</script>',
        response.text,
        re.S,
    )
    return json.loads(script[1])


def _post(client, path, payload):
    csrf = client.get("/api/csrf").json()["csrf_token"]
    return client.post(path, json=payload, headers={"X-CSRF-Token": csrf})


def test_thread_is_shared_by_widget_and_full_page_and_revoked_on_clear(
    client, settings, source_document
):
    database = client.app.state.civic_database
    civic_store.upsert_documents(database, [source_document])
    ask = "What was on the latest Newark council agenda?"
    reply = _post(client, "/api/civic/chat", {"question": ask, "mode": "search"})
    assert reply.status_code == 200
    cookie = client.cookies["newark-chat"]
    assert re.fullmatch("[a-f0-9]{64}", cookie)
    assert "httponly" in reply.headers["set-cookie"].lower()
    assert "samesite=lax" in reply.headers["set-cookie"].lower()
    result = reply.json()
    assert re.fullmatch("[a-f0-9]{32}", result["turn_id"])
    draft = {"draft": "Make your answer shorter", "mode": "search", "meeting": None}
    assert _post(client, "/api/civic/conversation/draft", draft).is_success
    expected = _saved(client, "/")
    assert expected == _saved(client)
    assert expected["draft"] == draft["draft"]
    turn = expected["turns"][0]
    assert turn["id"] == result["turn_id"]
    assert turn["result"]["sources"] == result["sources"]
    assert "usage" not in turn["result"]
    with TestClient(create_app(settings), base_url=settings.origin) as second:
        assert _saved(second)["turns"] == []
        second.cookies.update(client.cookies)
        assert _saved(second) == expected
        assert _post(client, "/api/civic/conversation/clear", {}).is_success
        assert "newark-chat" not in client.cookies
        assert _saved(second)["turns"] == []
        assert _post(client, "/api/civic/conversation/draft", draft).is_success
        assert client.cookies["newark-chat"] != cookie
        assert _saved(second)["draft"] == ""


def test_cookie_account_boundaries_expiry_and_input_limits(client, settings):
    draft = {"draft": "Private member draft", "mode": "search", "meeting": None}
    credentials = {"username": "cookie_member", "password": "unique test passphrase 74"}
    security.signup(settings, **credentials)
    assert _post(client, "/api/login", credentials).is_success
    member = _saved(client)["owner"]
    assert _post(client, "/api/civic/conversation/draft", draft).is_success
    assert _saved(client)["draft"] == draft["draft"]
    assert _post(client, "/api/logout", {}).is_success
    assert _saved(client)["draft"] == ""
    csrf = client.get("/api/csrf").json()["csrf_token"]
    stale = client.post(
        "/api/civic/conversation/draft",
        json=draft,
        headers={
            "X-CSRF-Token": csrf,
            "X-Civic-Chat-Owner": member,
        },
    )
    assert stale.status_code == 409
    assert client.post("/api/civic/conversation/draft", json=draft).status_code == 403
    assert (
        _post(
            client, "/api/civic/conversation/draft", {**draft, "turns": []}
        ).status_code
        == 422
    )
    assert (
        _post(
            client, "/api/civic/conversation/draft", {**draft, "draft": "x" * 1010}
        ).status_code
        == 422
    )
    assert _post(client, "/api/civic/conversation/draft", draft).is_success
    assert _saved(client)["draft"] == draft["draft"]
    with closing(
        sqlite3.connect(settings.database.with_name("civic-conversations.sqlite3"))
    ) as db:
        db.execute("UPDATE conversations SET expires=0")
        db.commit()
    assert _saved(client)["draft"] == ""


def test_refused_private_prompts_do_not_enter_browser_history(client):
    sample = "OPENAI_API_KEY=controlled_demo_not_a_key"
    assert _post(
        client,
        "/api/civic/conversation/draft",
        {"draft": sample, "mode": "search", "meeting": None},
    ).is_success
    assert _saved(client)["draft"] == ""
    response = _post(client, "/api/civic/chat", {"question": sample, "mode": "search"})
    assert response.json()["status_guard"] == "instruction_override"
    state = _saved(client)
    assert sample not in json.dumps(state)
    assert state["turns"][0]["question"] == "Private question omitted"


def test_retention_worker_can_skip_uninitialized_or_busy_storage(tmp_path):
    path = tmp_path / "civic-conversations.sqlite3"
    marker = tmp_path / "civic.sqlite3"
    civic_conversation.prune(marker)
    assert not path.exists()
    with closing(sqlite3.connect(path)) as connection:
        civic_conversation.prune(marker)
        connection.execute("CREATE TABLE conversations (expires INTEGER)")
        connection.execute("INSERT INTO conversations VALUES (0)")
        connection.commit()
        connection.execute("BEGIN EXCLUSIVE")
        civic_conversation.prune(marker)
        connection.commit()
        civic_conversation.prune(marker)
        assert connection.execute("SELECT * FROM conversations").fetchall() == []
