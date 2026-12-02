"""Private dashboard choices use disposable accounts and no provider requests."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app import civic_preferences as preferences
from app import database, security
from app.main import create_app

PASSWORD = "disposable dashboard layout test passphrase"


@pytest.fixture
def desk(settings, monkeypatch):
    """Reuse the normal app factory with isolated credentials/data."""
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("CIVIC_AI_ENABLED", "0")
    application = create_app(settings)
    users = {
        name: security.signup(settings, name, PASSWORD)
        for name in ("layout_owner", "layout_other")
    }
    with TestClient(application, base_url=settings.origin) as client:
        yield SimpleNamespace(
            client=client, application=application, settings=settings, users=users
        )


def _login(desk, username="layout_owner"):
    token = desk.client.get("/api/csrf").json()["csrf_token"]
    response = desk.client.post(
        "/api/login",
        json={"username": username, "password": PASSWORD},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    return desk.client.get("/api/csrf").json()["csrf_token"]


def _layout(client):
    response = client.get("/api/preferences/dashboard")
    assert response.status_code == 200
    assert "no-store" in response.headers["Cache-Control"]
    assert "cookie" in response.headers["Vary"].lower()
    result = response.json()
    return {key: result[key] for key in ("revision", "widgets")}


def _custom():
    result = preferences.default_layout()
    weather = result["widgets"].pop()
    weather["width"] = "wide"
    result["widgets"].insert(0, weather)
    next(row for row in result["widgets"] if row["key"] == "budget")["hidden"] = True
    return result


def _save(desk, values, token, **headers):
    return desk.client.post(
        "/api/preferences/dashboard",
        json=values,
        headers={"X-CSRF-Token": token, **headers},
    )


def test_layout_requires_current_session_csrf_and_has_no_owner_selector(desk):
    """Knowing another account ID, including as admin, cannot target its layout."""
    assert desk.client.get("/api/preferences/dashboard").status_code == 401
    assert (
        desk.client.post("/api/preferences/dashboard", json=_custom()).status_code
        == 401
    )
    assert (
        desk.client.get("/settings/dashboard", follow_redirects=False).headers[
            "Location"
        ]
        == "/login"
    )
    token = _login(desk)
    assert _save(desk, _custom(), "wrong").status_code == 403
    assert _layout(desk.client) == preferences.default_layout()
    marker = desk.client.get("/api/preferences/dashboard").json()["owner_marker"]
    saved = _save(desk, _custom(), token)
    assert saved.status_code == 200 and saved.json()["revision"] == 1
    owner_layout = saved.json()

    database.set_role(desk.settings, "layout_other", "admin")
    token = _login(desk, "layout_other")
    assert _layout(desk.client) == preferences.default_layout()
    assert (
        _save(
            desk, preferences.default_layout(), token, **{"X-Dashboard-Owner": marker}
        ).status_code
        == 409
    )
    forged = {**_custom(), "user_id": desk.users["layout_owner"]["id"]}
    assert _save(desk, forged, token).status_code == 422
    assert (
        desk.client.get(
            "/api/preferences/dashboard",
            params={"user_id": desk.users["layout_owner"]["id"]},
        ).status_code
        == 422
    )
    other_layout = preferences.default_layout()
    other_layout["widgets"][0]["hidden"] = True
    assert _save(desk, other_layout, token).status_code == 200
    _login(desk)
    assert _layout(desk.client) == owner_layout
    public = desk.client.get("/api/preferences/dashboard").text
    for private in (
        desk.users["layout_owner"]["id"],
        desk.users["layout_other"]["id"],
        desk.settings.secret,
        str(desk.settings.database),
        "layout_owner",
        "layout_other",
    ):
        assert private not in public


def test_layout_survives_application_reload_and_user_deletion_cascades(desk):
    """Saved preferences survive a fresh app instance and remain tied to its owner."""
    token = _login(desk)
    saved = _save(desk, _custom(), token).json()
    application = create_app(desk.settings)
    with TestClient(application, base_url=desk.settings.origin) as reloaded:
        temporary = SimpleNamespace(client=reloaded)
        _login(temporary)
        assert _layout(reloaded) == saved
    with database.connect(desk.settings) as connection:
        connection.execute(
            "DELETE FROM users WHERE id=?", (desk.users["layout_owner"]["id"],)
        )
        assert (
            connection.execute(
                "SELECT 1 FROM dashboard_preferences WHERE user_id=?",
                (desk.users["layout_owner"]["id"],),
            ).fetchone()
            is None
        )
    assert desk.client.get("/api/preferences/dashboard").status_code == 401


@pytest.mark.parametrize(
    "change",
    [
        "duplicate",
        "missing",
        "unknown",
        "pixel_size",
        "string_hidden",
        "boolean_revision",
        "negative_revision",
        "huge_revision",
        "extra",
    ],
)
def test_invalid_layout_cannot_change_saved_preferences(desk, change):
    """Only a complete bounded permutation with controlled widths can be stored."""
    token = _login(desk)
    values = preferences.default_layout()
    if change == "duplicate":
        values["widgets"][-1]["key"] = "snapshot"
    elif change == "missing":
        values["widgets"].pop()
    elif change == "unknown":
        values["widgets"][0]["key"] = "private-account-directory"
    elif change == "pixel_size":
        values["widgets"][0]["width"] = "10000px"
    elif change == "string_hidden":
        values["widgets"][0]["hidden"] = "false"
    elif change == "boolean_revision":
        values["revision"] = True
    elif change == "negative_revision":
        values["revision"] = -1
    elif change == "huge_revision":
        values["revision"] = preferences.MAX_REVISION + 1
    else:
        values["widgets"][0]["css"] = "url(https://example.invalid)"
    assert _save(desk, values, token).status_code == 422
    assert _layout(desk.client) == preferences.default_layout()


def test_request_bounds_and_html_settings_conflicts_keep_choices(desk):
    """Old tabs cannot overwrite newer choices; reset also increments the version."""
    token = _login(desk)
    response = desk.client.get("/settings/dashboard")
    stale = dict(response.context["form_values"])
    stale.update(csrf_token=response.context["csrf_token"], action="save")
    assert (
        desk.client.post(
            "/api/preferences/dashboard",
            content=b"x" * 4097,
            headers={"X-CSRF-Token": token, "Content-Type": "application/json"},
        ).status_code
        == 413
    )
    custom = _save(desk, _custom(), token).json()
    conflict = _save(desk, preferences.default_layout(), token)
    assert conflict.status_code == 409 and conflict.json()["layout"] == custom
    stale["width_weather"] = "wide"
    rejected = desk.client.post("/settings/dashboard", data=stale)
    assert rejected.status_code == 409
    assert rejected.context["conflict"] is True
    assert rejected.context["form_values"]["width_weather"] == "wide"
    assert rejected.context["form_values"]["revision"] == "0"

    response = desk.client.get("/settings/dashboard")
    form = dict(response.context["form_values"])
    form.update(csrf_token=response.context["csrf_token"], action="save")
    form["position_weather"] = form["position_snapshot"]
    invalid = desk.client.post("/settings/dashboard", data=form)
    assert invalid.status_code == 422
    assert (
        invalid.context["form_values"]["position_weather"] == form["position_snapshot"]
    )
    response = desk.client.get("/settings/dashboard")
    form = dict(response.context["form_values"])
    form.update(csrf_token=response.context["csrf_token"], action="reset")
    reset = desk.client.post("/settings/dashboard", data=form, follow_redirects=False)
    assert reset.status_code == 303
    assert _layout(desk.client) == preferences.default_layout(2)
    assert desk.client.post("/settings/dashboard", data=form).status_code == 409
    assert _layout(desk.client)["revision"] == 2
