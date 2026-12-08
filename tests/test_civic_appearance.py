"""Account appearance uses an independent, authenticated settings write."""

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app import civic_preferences as preferences
from app import database, security
from app.main import create_app

PASSWORD = "disposable theme account passphrase"


def sign_in(client, name):
    token = client.get("/api/csrf").json()["csrf_token"]
    response = client.post(
        "/api/login",
        json={"username": name, "password": PASSWORD},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    return client.get("/api/csrf").json()["csrf_token"]


def test_independent_appearance_survives_restart_and_session_changes(client, settings):
    owner = security.signup(settings, "appearance_owner", PASSWORD)
    other = security.signup(settings, "appearance_other", PASSWORD)
    assert preferences.appearance(settings, None) == "auto"
    assert preferences.appearance(settings, {"role": "member"}) == "auto"
    assert preferences.appearance(settings, owner) == "auto"
    with database.connect(settings) as conn:
        assert not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='civic_appearance'"
        ).fetchone()

    token = sign_in(client, owner["username"])
    response = client.post(
        "/settings/appearance",
        data={"appearance": "dark", "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/settings/dashboard?appearance_saved=1"
    assert preferences.appearance(settings, owner) == "dark"
    assert preferences.appearance(settings, other) == "auto"

    with TestClient(create_app(settings), base_url=settings.origin) as another_device:
        sign_in(another_device, owner["username"])
        assert 'data-theme="dark"' in another_device.get("/ask").text

    other_token = sign_in(client, other["username"])
    assert (
        client.post(
            "/settings/appearance", data={"appearance": "light", "csrf_token": token}
        ).status_code
        == 403
    )
    for choice in ("light", "auto"):
        response = client.post(
            "/settings/appearance",
            data={"appearance": choice, "csrf_token": other_token},
            headers={"Accept": "application/json"},
        )
        assert response.json() == {"appearance": choice}
        assert "no-store" in response.headers["cache-control"]
        assert preferences.appearance(settings, other) == choice
        assert preferences.appearance(settings, owner) == "dark"


def test_invalid_or_unauthorized_form_leaves_appearance_intact(client, settings):
    user = security.signup(settings, "appearance_checks", PASSWORD)
    path = "/settings/appearance"
    assert client.post(path, data={"appearance": "dark"}).status_code == 401
    token = sign_in(client, user["username"])
    form = {"appearance": "light", "csrf_token": token}
    headers = {"Accept": "application/json"}
    assert client.post(path, data=form, headers=headers).status_code == 200
    assert client.post(path, data={"appearance": "dark"}).status_code == 403
    assert (
        client.post(
            path, data=form, headers={"Origin": "https://example.com"}
        ).status_code
        == 403
    )
    assert client.post(path, data={**form, "user_id": user["id"]}).status_code == 422
    assert client.post(path + "?user_id=anything", data=form).status_code == 422
    assert client.post(path, json=form, headers=headers).status_code == 415
    for value in ("sepia", "", "Dark"):
        response = client.post(
            path, data={**form, "appearance": value}, headers=headers
        )
        assert response.status_code == 422
    assert preferences.appearance(settings, user) == "light"


def test_concurrent_theme_and_layout_saves_preserve_both(client, settings):
    user = security.signup(settings, "appearance_layout", PASSWORD)
    layout = preferences.default_layout()
    layout["widgets"].reverse()
    with ThreadPoolExecutor(max_workers=2) as pool:
        layout_save = pool.submit(preferences.save, settings, user["id"], layout)
        theme_save = pool.submit(
            preferences.save_appearance, settings, user["id"], "dark"
        )
        theme_save.result()
        assert preferences.load(settings, user["id"]) == layout_save.result()
    assert preferences.appearance(settings, user) == "dark"
    preferences.save(settings, user["id"], preferences.default_layout(revision=1))
    assert preferences.appearance(settings, user) == "dark"
    with database.connect(settings) as conn:
        conn.execute("DELETE FROM users WHERE id=?", (user["id"],))
        assert not conn.execute("SELECT 1 FROM civic_appearance").fetchone()
