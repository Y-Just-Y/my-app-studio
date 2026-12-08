"""Account-owned Civic appearance and dashboard layout in the account database."""

import hashlib
import hmac
import json
import sqlite3
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app import database, security

WIDGETS = (
    {"key": "snapshot", "label": "Source snapshot", "width": "wide"},
    {"key": "council", "label": "Council agenda", "width": "wide"},
    {"key": "meeting", "label": "Next listed meeting", "width": "standard"},
    {"key": "budget", "label": "Introduced city budget", "width": "standard"},
    {"key": "census", "label": "Census city comparisons", "width": "wide"},
    {"key": "economy", "label": "Wider economy", "width": "standard"},
    {"key": "weather", "label": "Weather and clock", "width": "standard"},
)
KEYS = tuple(widget["key"] for widget in WIDGETS)
MAX_REVISION = 2_147_483_647
APPEARANCES = ("auto", "light", "dark")


class Widget(BaseModel):
    """Only known modules and responsive sizes can be saved."""

    model_config = ConfigDict(extra="forbid", strict=True)
    key: Literal[
        "snapshot", "council", "meeting", "budget", "census", "economy", "weather"
    ]
    hidden: bool
    width: Literal["standard", "wide"]


class Revision(BaseModel):
    """An account tab must name the saved version it started from."""

    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0, le=MAX_REVISION)


class Layout(Revision):
    """The ordered list always includes every module, including hidden ones."""

    widgets: list[Widget] = Field(min_length=len(KEYS), max_length=len(KEYS))

    @model_validator(mode="after")
    def complete(self):
        """A duplicate cannot replace a missing module."""
        if {widget.key for widget in self.widgets} != set(KEYS):
            raise ValueError("Include each dashboard section exactly once.")
        return self


class PreferenceConflict(ValueError):
    """Another tab already changed this account's layout."""


class PreferenceUnavailable(ValueError):
    """Return a useful message without exposing database paths or details."""


def initialize(settings):
    """Add one table; users, roles and existing application data stay intact."""
    with database.connect(settings) as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS dashboard_preferences (
                 user_id TEXT PRIMARY KEY NOT NULL
                   REFERENCES users(id) ON DELETE CASCADE,
                 revision INTEGER NOT NULL CHECK(revision >= 1),
                 widgets_json TEXT NOT NULL CHECK(length(widgets_json) <= 4096)
               )""")


def appearance(settings, user):
    """Use the device setting for guests, older accounts or unreadable preferences."""
    if not user or not user.get("id"):
        return "auto"
    try:
        with database.connect(settings) as connection:
            row = connection.execute(
                "SELECT theme FROM civic_appearance WHERE user_id=?", (user["id"],)
            ).fetchone()
    except sqlite3.Error:
        return "auto"
    return row["theme"] if row and row["theme"] in APPEARANCES else "auto"


def save_appearance(settings, user_id, theme):
    """Save this one value without touching the layout or its revision."""
    if theme not in APPEARANCES:
        raise ValueError("Choose Auto, Light or Dark.")
    try:
        with database.connect(settings) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""CREATE TABLE IF NOT EXISTS civic_appearance (
                user_id TEXT PRIMARY KEY NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                theme TEXT NOT NULL CHECK(theme IN ('auto','light','dark'))
            )""")
            connection.execute(
                """INSERT INTO civic_appearance(user_id,theme) VALUES(?,?)
                   ON CONFLICT(user_id) DO UPDATE SET theme=excluded.theme""",
                (user_id, theme),
            )
    except sqlite3.Error:
        raise PreferenceUnavailable("Your appearance could not be saved.") from None


def default_layout(revision=0):
    """Return a fresh copy; no browser or account shares a mutable default."""
    return {
        "revision": revision,
        "widgets": [
            {"key": widget["key"], "hidden": False, "width": widget["width"]}
            for widget in WIDGETS
        ],
    }


def load(settings, user_id):
    """Read only the authenticated caller's row, never a client-selected owner."""
    try:
        with database.connect(settings) as connection:
            row = connection.execute(
                "SELECT revision,widgets_json FROM dashboard_preferences "
                "WHERE user_id=?",
                (user_id,),
            ).fetchone()
        if row is None:
            return default_layout()
        try:
            return Layout.model_validate(
                {
                    "revision": row["revision"],
                    "widgets": json.loads(row["widgets_json"]),
                }
            ).model_dump()
        except (ValidationError, ValueError, TypeError):
            return {
                **default_layout(row["revision"]),
                "notice": (
                    "Your saved layout could not be read. Defaults are shown; "
                    "save or reset them in dashboard settings."
                ),
            }
    except sqlite3.Error:
        raise PreferenceUnavailable(
            "Dashboard settings are temporarily unavailable."
        ) from None


def save(settings, user_id, values):
    """Check and increment the version in the same account-scoped transaction."""
    layout = Layout.model_validate(values)
    if layout.revision == MAX_REVISION:
        raise PreferenceUnavailable(
            "The dashboard layout version limit has been reached."
        )
    try:
        with database.connect(settings) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT revision FROM dashboard_preferences WHERE user_id=?", (user_id,)
            ).fetchone()
            current = row["revision"] if row else 0
            if current != layout.revision:
                raise PreferenceConflict(
                    "Another tab changed your dashboard. Your choices are kept. "
                    "Reload the saved layout before trying again."
                )
            result = layout.model_dump()
            result["revision"] += 1
            connection.execute(
                """INSERT INTO dashboard_preferences VALUES(?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET
                   revision=excluded.revision,widgets_json=excluded.widgets_json""",
                (user_id, result["revision"], json.dumps(result["widgets"])),
            )
            return result
    except sqlite3.Error:
        raise PreferenceUnavailable("Dashboard settings could not be saved.") from None


def page_context(request):
    """Supply private layout context to both home and its refreshed fragment."""
    user = security.authenticate(request)
    values = {
        "dashboard_layout": default_layout(),
        "dashboard_editable": bool(user),
        "dashboard_widgets": WIDGETS,
        "dashboard_owner_marker": "anonymous",
        "dashboard_layout_notice": "",
    }
    if user:
        settings = request.app.state.settings
        try:
            values["dashboard_layout"] = load(settings, user["id"])
            values["dashboard_layout_notice"] = values["dashboard_layout"].get(
                "notice", ""
            )
        except PreferenceUnavailable as error:
            values["dashboard_layout_notice"] = str(error)
            values["dashboard_editable"] = False
        values["dashboard_owner_marker"] = owner_marker(settings, user["id"])
    return values


def owner_marker(settings, user_id):
    """Distinguish account changes without sending a session or account identity."""
    return hmac.new(
        settings.secret.encode(), ("dashboard:" + user_id).encode(), hashlib.sha256
    ).hexdigest()[:24]
