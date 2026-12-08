"""Observe Newark's public council calendar from the worker, and read its last check."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import time

import httpx

from app.private_files import private_file

CALENDAR_URL = "https://newark.legistar.com/Calendar.aspx"
FRESH_FOR = timedelta(minutes=12)
MIN_INTERVAL = timedelta(minutes=4)
MAX_BYTES = 64 * 1024
TITLE = re.compile(rb"<title(?:\s[^>]*)?>([^<]*)</title\s*>", re.I)
CALENDAR_TITLE = re.compile(
    rb"(?:(?:city of )?newark(?: nj| new jersey)? (?:meeting )?calendar|"
    rb"(?:meeting )?calendar (?:city of )?newark(?: nj| new jersey)?)"
)
LABELS = {
    "available": "Available",
    "restricted": "Check blocked",
    "unavailable": "Unavailable from Civic",
    "unverified": "Unverified",
    "overdue": "Check overdue",
}


def _path(database):
    path = Path(database).absolute().with_name("civic-legistar-status.json")
    if any(
        candidate.is_symlink() or candidate.is_junction()
        for candidate in (path, *path.parents)
    ):
        raise ValueError("The calendar status requires an ordinary runtime path.")
    return path


def _observation(response):
    if response.headers.get("cf-mitigated", "").lower() == "challenge":
        return "challenge"
    if response.status_code != 200:
        return response.status_code
    if "text/html" not in response.headers.get("content-type", "").lower():
        return "unexpected"
    # Only the document title is needed. A challenge or generic HTML error can
    # also return HTTP 200, so a successful HTTP status alone cannot verify it.
    prefix = bytearray()
    deadline = time.monotonic() + 8
    for block in response.iter_bytes():
        if time.monotonic() >= deadline:
            return "unexpected"
        prefix.extend(block[: MAX_BYTES - len(prefix)])
        title = TITLE.search(prefix)
        if title:
            words = b" ".join(re.findall(rb"[a-z]+", title[1].lower()))
            return "calendar" if CALENDAR_TITLE.fullmatch(words) else "unexpected"
        if len(prefix) >= MAX_BYTES:
            break
    return "unexpected"


def _probe():
    try:
        with httpx.stream(
            "GET",
            CALENDAR_URL,
            timeout=5,
            follow_redirects=False,
            trust_env=False,
            headers={
                "User-Agent": "NewarkCivicPulse/1.0 (https://civic.lwdgyasteri.com)",
                "Accept": "text/html",
            },
        ) as response:
            return _observation(response)
    except httpx.RequestError:
        return "unreachable"


def _describe(outcome):
    if outcome == "calendar":
        return "available", "Civic reached Newark’s public meeting calendar."
    if outcome == "challenge" or (
        isinstance(outcome, int) and outcome in (401, 403, 429)
    ):
        detail = (
            "Legistar presented an access challenge."
            if outcome == "challenge"
            else f"Legistar returned HTTP {outcome} to Civic."
        )
        return "restricted", detail + " The calendar may still open in your browser."
    if outcome == "unreachable":
        return "unavailable", "Civic could not reach the calendar on its last check."
    if isinstance(outcome, int) and 100 <= outcome <= 599:
        if outcome >= 500 or outcome in (404, 410):
            return "unavailable", f"The calendar returned HTTP {outcome} to Civic."
        return (
            "unverified",
            f"Civic received HTTP {outcome} and could not verify the calendar.",
        )
    if outcome == "unexpected":
        return (
            "unverified",
            "Legistar responded, but Civic could not verify the calendar page.",
        )
    raise ValueError("Unknown calendar check result.")


def _saved(database, now):
    path = _path(database)
    if not path.is_file() or path.stat().st_size > 512:
        return None
    value = json.loads(path.read_bytes())
    checked = datetime.fromisoformat(value["checked_at"])
    if checked.utcoffset() is None or checked > now:
        return None
    status, detail = _describe(value["outcome"])
    return checked, status, detail


def read(database, now):
    """Return the dated public check without issuing any network or file writes."""
    status, detail = "unverified", "Civic has no recent calendar check."
    checked = None
    try:
        if saved := _saved(database, now):
            checked, status, detail = saved
            if now - checked > FRESH_FOR:
                status, detail = (
                    "overdue",
                    "The latest check is too old to confirm availability.",
                )
    except (KeyError, OSError, TypeError, ValueError):
        pass
    return {
        "status": status,
        "label": LABELS[status],
        "detail": detail,
        "checked_at": checked.isoformat() if checked else None,
        "url": CALENDAR_URL,
    }


def _save(path, value):
    descriptor, temporary = tempfile.mkstemp(prefix=".legistar-", dir=path.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream)
        private_file(temporary)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def refresh(database):
    """Run one bounded observation per worker tick and replace its cache atomically."""
    from app.civic_refresh import (  # pylint: disable=import-outside-toplevel
        RefreshBusy,
        writer_lock,
    )

    try:
        path = _path(database)
        with writer_lock(database):
            now = datetime.now(timezone.utc)
            checked = read(database, now)["checked_at"]
            if checked and now - datetime.fromisoformat(checked) < MIN_INTERVAL:
                return
            _save(path, {"outcome": _probe(), "checked_at": now.isoformat()})
    except (RefreshBusy, OSError, ValueError):
        # A skipped or unsaved observation naturally ages into an overdue check.
        return
