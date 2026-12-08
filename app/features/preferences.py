"""Private dashboard settings: authenticated, CSRF protected and owner scoped."""

import json
import re
from urllib.parse import parse_qsl

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import ValidationError

from app import civic_preferences as preferences
from app import security
from app.features.accounts import api_csrf, render

router = APIRouter()
LAYOUT_FIELDS = {"csrf_token", "revision", "action"} | {
    prefix + key
    for key in preferences.KEYS
    for prefix in ("position_", "width_", "visible_")
}


async def _body(request, maximum=8192):
    body = bytearray()
    async for block in request.stream():
        body.extend(block)
        if len(body) > maximum:
            raise HTTPException(413, "Dashboard settings are too large.")
    return body


def _private(value, status=200):
    return JSONResponse(
        value,
        status_code=status,
        headers={"Cache-Control": "no-store", "Vary": "Cookie"},
    )


def _no_selector(request):
    if request.query_params:
        raise HTTPException(422, "Dashboard settings use only your current account.")


@router.get("/api/preferences/dashboard")
def dashboard_preferences(request: Request):
    """An administrator uses the same own-account lookup as any member."""
    user = security.require_user(request)
    _no_selector(request)
    try:
        return _private(
            {
                **preferences.load(request.app.state.settings, user["id"]),
                "owner_marker": preferences.owner_marker(
                    request.app.state.settings, user["id"]
                ),
            }
        )
    except preferences.PreferenceUnavailable as error:
        raise HTTPException(503, str(error)) from None


@router.post("/api/preferences/dashboard")
async def save_dashboard_preferences(request: Request):
    """The JSON shape has no account selector or arbitrary CSS sizes."""
    user = security.require_user(request)
    api_csrf(request)
    _no_selector(request)
    marker = request.headers.get("X-Dashboard-Owner")
    if marker is not None and marker != preferences.owner_marker(
        request.app.state.settings, user["id"]
    ):
        return _private(
            {
                "detail": "The signed-in account changed. Reload the dashboard "
                "before saving this layout.",
                "account_changed": True,
            },
            409,
        )
    if request.headers.get("content-type", "").partition(";")[0] != "application/json":
        raise HTTPException(415, "Submit dashboard settings as JSON.")
    try:
        values = json.loads(await _body(request, 4096))
        result = preferences.save(request.app.state.settings, user["id"], values)
        return _private(result)
    except preferences.PreferenceConflict as error:
        return _private(
            {
                "detail": str(error),
                "layout": preferences.load(request.app.state.settings, user["id"]),
            },
            409,
        )
    except preferences.PreferenceUnavailable as error:
        raise HTTPException(503, str(error)) from None
    except (ValidationError, ValueError, UnicodeError):
        raise HTTPException(
            422, "Use each section once with a valid size and visibility."
        ) from None


def _form_defaults(layout):
    values = {"revision": str(layout["revision"])}
    for position, widget in enumerate(layout["widgets"], 1):
        key = widget["key"]
        values["position_" + key] = str(position)
        values["width_" + key] = widget["width"]
        if not widget["hidden"]:
            values["visible_" + key] = "yes"
    return values


def _settings(request, user, feedback=None):
    feedback = feedback or {}
    layout = preferences.load(request.app.state.settings, user["id"])
    response = render(
        request,
        "dashboard_settings.html",
        {
            "layout": layout,
            "widgets": preferences.WIDGETS,
            "form_values": feedback.get("form", _form_defaults(layout)),
            "error": feedback.get("error"),
            "conflict": feedback.get("conflict", False),
            "saved": request.query_params.get("saved") == "1",
            "appearance_saved": request.query_params.get("appearance_saved") == "1",
            "appearance_error": feedback.get("appearance_error"),
        },
        status=feedback.get("status", 200),
    )
    response.headers["Vary"] = "Cookie"
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/settings/dashboard", include_in_schema=False)
def dashboard_settings(request: Request):
    """All sections remain available here, including sections hidden at home."""
    user = security.authenticate(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return _settings(request, user)


async def _form(request, expected):
    if request.headers.get("content-type", "").partition(";")[0] != (
        "application/x-www-form-urlencoded"
    ):
        raise HTTPException(415, "Submit the dashboard form without file uploads.")
    try:
        pairs = parse_qsl(
            (await _body(request)).decode("utf-8"),
            keep_blank_values=True,
            strict_parsing=True,
            max_num_fields=32,
        )
    except (ValueError, UnicodeError):
        raise HTTPException(422, "Submit each dashboard field once.") from None
    values = dict(pairs)
    if len(values) != len(pairs) or set(values) - expected:
        raise HTTPException(422, "Submit only the dashboard fields shown.")
    security.require_csrf(request, values.pop("csrf_token", None))
    return values


@router.post("/settings/appearance", include_in_schema=False)
async def save_appearance_settings(request: Request):
    """An enhanced settings form and its native fallback share the same write."""
    user = security.require_user(request)
    _no_selector(request)
    values = await _form(request, {"csrf_token", "appearance"})
    theme = values.get("appearance")
    wants_json = any(
        item.strip() == "application/json"
        for item in request.headers.get("accept", "").split(",")
    )
    try:
        preferences.save_appearance(request.app.state.settings, user["id"], theme)
    except (preferences.PreferenceUnavailable, ValueError) as error:
        status = 503 if isinstance(error, preferences.PreferenceUnavailable) else 422
        if wants_json:
            return _private({"detail": str(error)}, status)
        return _settings(
            request, user, {"appearance_error": str(error), "status": status}
        )
    if wants_json:
        return _private({"appearance": theme})
    return RedirectResponse("/settings/dashboard?appearance_saved=1", status_code=303)


def _form_layout(values):
    revision = values.get("revision", "")
    if not re.fullmatch(r"0|[1-9][0-9]{0,9}", revision):
        raise ValueError("Use the current saved layout version.")
    version = preferences.Revision.model_validate({"revision": int(revision)}).revision
    if values.get("action") == "reset":
        return preferences.default_layout(version)
    if values.get("action") != "save":
        raise ValueError("Choose Save layout or Reset to defaults.")
    rows = []
    for key in preferences.KEYS:
        position = values.get("position_" + key, "")
        if not re.fullmatch(r"[1-7]", position):
            raise ValueError("Give every section a position from 1 to 7.")
        visible = values.get("visible_" + key)
        if visible not in {None, "yes"}:
            raise ValueError("Use the visible checkboxes shown.")
        rows.append(
            (
                int(position),
                {
                    "key": key,
                    "hidden": visible is None,
                    "width": values.get("width_" + key),
                },
            )
        )
    if {row[0] for row in rows} != set(range(1, len(preferences.KEYS) + 1)):
        raise ValueError(
            "Use each position from 1 to 7 once; two sections share a position."
        )
    return {"revision": version, "widgets": [row[1] for row in sorted(rows)]}


@router.post("/settings/dashboard", include_in_schema=False)
async def save_dashboard_settings(request: Request):
    """The complete settings form works without JavaScript."""
    user = security.require_user(request)
    values = await _form(request, LAYOUT_FIELDS)
    try:
        preferences.save(request.app.state.settings, user["id"], _form_layout(values))
        return RedirectResponse("/settings/dashboard?saved=1", status_code=303)
    except preferences.PreferenceConflict as error:
        return _settings(
            request,
            user,
            {"form": values, "error": str(error), "conflict": True, "status": 409},
        )
    except preferences.PreferenceUnavailable as error:
        return _settings(
            request, user, {"form": values, "error": str(error), "status": 503}
        )
    except (ValidationError, ValueError):
        return _settings(
            request,
            user,
            {
                "form": values,
                "error": "Check the positions, visibility and sizes. "
                "Use each position once.",
                "status": 422,
            },
        )
