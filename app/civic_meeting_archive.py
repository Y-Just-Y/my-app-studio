"""Bounded nightly discovery of exact public Newark recording associations.

The official publisher's Videos RSS supplies clip URLs. No clip ID is guessed,
no file/video is downloaded, and this module is never called by a profile view.
"""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

FEED_URL = "https://newark.granicus.com/ViewPublisherRSS.php?view_id=2&mode=video"
PUBLISHER_URL = "https://newark.granicus.com/ViewPublisher.php?view_id=2"
FEED_TITLE = "City of Newark, NJ: Live Proceedings for Insite (Videos Feed)"
MAX_BYTES = 2_000_000
MAX_ROWS = 200
MAX_MEETINGS = 50
LOOKBACK_DAYS = 90
HTTP_TIMEOUT = httpx.Timeout(15, connect=5)
_TIME = re.compile(r"(1[0-2]|0?[1-9]):([0-5][0-9])\s*(AM|PM)", re.I)
_TITLE = re.compile(
    r"Municipal Council on ([0-9]{4}-[0-9]{2}-[0-9]{2}) "
    r"((?:1[0-2]|0?[1-9]):[0-5][0-9]\s*(?:AM|PM)) - "
    r"(?:REGULAR|SPECIAL) MEETING - "
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) ([0-9]{1,2}), ([0-9]{4})"
)
_MONTHS = {
    name: number
    for number, name in enumerate(
        (
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
        ),
        1,
    )
}
CHECK_MESSAGES = {
    "matched": "An exact public recording match was found "
    "at the last successful check.",
    "not_found": "No matching public recording was found at the last successful check.",
    "ambiguous": "Several recording links matched this schedule. "
    "No automatic association was made.",
    "error": "The latest recording check failed. "
    "A previously validated link, if any, was kept.",
}


class ArchiveError(ValueError):
    """Only a fixed safe error code leaves the importer boundary."""

    def __init__(self, code="invalid_response"):
        self.code = (
            code if code in {"invalid_response", "unavailable"} else "invalid_response"
        )
        super().__init__("The official recording archive could not be checked.")


def _time(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    match = _TIME.fullmatch(" ".join(value.split()))
    return f"{int(match[1])}:{match[2]}{match[3].upper()}" if match else None


def _identity(source):
    metadata = source.get("metadata")
    if not isinstance(metadata, dict) or metadata.get("kind") != "meeting":
        return None
    identifier = metadata.get("event_id")
    if (
        metadata.get("body") != "Municipal Council"
        or isinstance(identifier, bool)
        or not isinstance(identifier, int)
        or identifier < 1
        or source.get("source_id") != f"newark-meeting-{identifier}"
    ):
        return None
    try:
        day = date.fromisoformat(metadata.get("meeting_date"))
    except (TypeError, ValueError):
        return None
    scheduled = _time(metadata.get("meeting_time"))
    return (day.isoformat(), scheduled) if scheduled else None


def _title_identity(value):
    if not isinstance(value, str) or len(value) > 300:
        return None
    match = _TITLE.fullmatch(" ".join(value.split()))
    if not match:
        return None
    try:
        day = date.fromisoformat(match[1])
        suffix = date(int(match[5]), _MONTHS[match[3]], int(match[4]))
    except ValueError:
        return None
    return (day.isoformat(), _time(match[2])) if day == suffix else None


def _player_url(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 1000
        or any(ord(char) < 33 for char in value)
        or "\\" in value
    ):
        return None
    try:
        parsed = urlsplit(value)
        valid_origin = (
            parsed.scheme == "https"
            and parsed.hostname == "newark.granicus.com"
            and parsed.port in (None, 443)
        )
        if not valid_origin or any(
            (
                parsed.username,
                parsed.password,
                parsed.fragment,
                parsed.path != "/MediaPlayer.php",
            )
        ):
            return None
        query = parse_qs(parsed.query, keep_blank_values=True)
        numeric_fields = ["clip_id"] + (["meta_id"] if "meta_id" in query else [])
        valid_ids = all(
            len(query.get(key, [])) == 1
            and re.fullmatch(r"[1-9][0-9]{0,11}", query[key][0])
            for key in numeric_fields
        )
        if (
            set(query) - {"view_id", "clip_id", "meta_id"}
            or query.get("view_id") != ["2"]
            or not valid_ids
        ):
            return None
        values = {
            key: query[key][0]
            for key in ("view_id", "clip_id", "meta_id")
            if key in query
        }
        return "https://newark.granicus.com/MediaPlayer.php?" + urlencode(values)
    except ValueError:
        return None


class _FeedParser(HTMLParser):
    """Parse only bounded RSS title/link fields, without executing source markup."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.counts = {"tags": 0, "roots": 0}
        self.rows = []
        self.channel = {}
        self.item = None
        self.capture = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        self.counts["tags"] += 1
        if self.counts["tags"] > 5000 or len(self.stack) >= 32:
            raise ArchiveError()
        if self.capture is not None:
            raise ArchiveError()
        self.stack.append(tag)
        if tag == "rss":
            self.counts["roots"] += 1
        if tag == "item":
            if self.item is not None or len(self.rows) >= MAX_ROWS:
                raise ArchiveError()
            self.item = {}
        if tag in {"title", "link", "gran:sourceurl"}:
            self.capture, self.parts = tag, []

    def handle_data(self, data):
        if self.capture:
            self.parts.append(data)
            if sum(map(len, self.parts)) > 2000:
                raise ArchiveError()

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            raise ArchiveError()
        if tag == self.capture:
            target = self.item if self.item is not None else self.channel
            if tag in target:
                raise ArchiveError()
            target[tag] = " ".join("".join(self.parts).split())
            self.capture, self.parts = None, []
        if tag == "item":
            self.rows.append(self.item)
            self.item = None


def parse_feed(raw):
    """Validate official feed self-identity and return only explicit usable links."""
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ArchiveError()
    if any(marker in raw.lower() for marker in (b"<!doctype", b"<!entity")):
        raise ArchiveError()
    parser = _FeedParser()
    try:
        parser.feed(raw.decode("utf-8"))
        parser.close()
    except (UnicodeError, ValueError, AssertionError):
        raise ArchiveError() from None
    expected = {"title": FEED_TITLE, "link": PUBLISHER_URL, "gran:sourceurl": FEED_URL}
    if (
        parser.stack
        or parser.counts["roots"] != 1
        or any(parser.channel.get(key) != value for key, value in expected.items())
    ):
        raise ArchiveError()
    result = []
    for row in parser.rows:
        identity, url = _title_identity(row.get("title")), _player_url(row.get("link"))
        if identity and url:
            result.append(
                {
                    "meeting_date": identity[0],
                    "meeting_time": identity[1],
                    "url": url,
                    "title": row["title"],
                }
            )
    return result


def fetch_archive(*, client=None):
    """Request one fixed HTTPS feed, with no redirects, retries or media downloads."""
    if client is None:
        with httpx.Client(
            timeout=HTTP_TIMEOUT,
            follow_redirects=False,
            trust_env=False,
            headers={
                "Accept": "application/rss+xml, application/xml",
                "User-Agent": "NewarkCivicPulse-recording-check/1.0",
            },
        ) as source:
            return fetch_archive(client=source)
    try:
        with client.stream(
            "GET",
            FEED_URL,
            follow_redirects=False,
            timeout=HTTP_TIMEOUT,
        ) as response:
            if response.status_code != 200 or str(response.url) != FEED_URL:
                raise ArchiveError("unavailable")
            parts, length = [], 0
            for part in response.iter_bytes():
                length += len(part)
                if length > MAX_BYTES:
                    raise ArchiveError()
                parts.append(part)
        return parse_feed(b"".join(parts))
    except httpx.HTTPError:
        raise ArchiveError("unavailable") from None


def saved_recording(source):
    """Revalidate a saved automatic association against this same current row."""
    metadata = source.get("metadata") if isinstance(source, dict) else None
    if not isinstance(metadata, dict):
        return None
    presentation = metadata.get("presentation", {})
    if not isinstance(presentation, dict):
        return None
    recording = presentation.get("archive_recording")
    if not isinstance(recording, dict) or recording.get("source_url") != FEED_URL:
        return None
    identity = _identity(source)
    if (
        not identity
        or _title_identity(recording.get("title")) != identity
        or (recording.get("meeting_date"), recording.get("meeting_time")) != identity
    ):
        return None
    url = _player_url(recording.get("official_url"))
    checked = _timestamp(recording.get("checked_at"))
    check = presentation.get("archive_check")
    if not isinstance(check, dict) or check.get("status") not in {"matched", "error"}:
        return None
    attempted = _timestamp(check.get("checked_at"))
    valid_dates = checked and attempted and checked <= attempted
    return {"url": url, "checked_at": checked} if url and valid_dates else None


def _timestamp(value):
    try:
        if not isinstance(value, str) or len(value) > 64:
            return None
        instant = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if instant.tzinfo is None:
        return None
    return instant.astimezone(timezone.utc).isoformat()


def public_check(source):
    """Expose only a fixed status message, fixed feed URL and valid check time."""
    metadata = source.get("metadata") if isinstance(source, dict) else None
    if not isinstance(metadata, dict):
        return None
    presentation = metadata.get("presentation", {})
    if not isinstance(presentation, dict):
        return None
    check = presentation.get("archive_check")
    if not isinstance(check, dict) or check.get("status") not in CHECK_MESSAGES:
        return None
    if check["status"] == "matched" and saved_recording(source) is None:
        return None
    checked = _timestamp(check.get("checked_at"))
    return (
        {
            "status": check["status"],
            "checked_at": checked,
            "source_url": FEED_URL,
            "message": CHECK_MESSAGES[check["status"]],
        }
        if checked
        else None
    )


def _meetings(database, as_of):
    path = Path(database)
    if path.is_symlink() or not path.is_file():
        return []
    lower = (as_of - timedelta(days=LOOKBACK_DAYS)).isoformat()
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    ) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT source_id,metadata,content_hash,version FROM civic_sources "
            "WHERE CASE WHEN json_valid(metadata) "
            "THEN json_extract(metadata,'$.kind') END='meeting' "
            "AND CASE WHEN json_valid(metadata) "
            "THEN json_extract(metadata,'$.meeting_date') END BETWEEN ? AND ? "
            "ORDER BY source_id LIMIT ?",
            (lower, as_of.isoformat(), MAX_MEETINGS + 1),
        ).fetchall()
    if len(rows) > MAX_MEETINGS:
        raise ArchiveError()
    result = [{**dict(row), "metadata": json.loads(row["metadata"])} for row in rows]
    return [row for row in result if _identity(row)]


def _patch(source, rows, checked_at, error, duplicate_schedule):
    metadata = {**source["metadata"]}
    presentation = metadata.get("presentation")
    presentation = {**presentation} if isinstance(presentation, dict) else {}
    status = "error"
    if error is None:
        identity = _identity(source)
        matches = {
            row["url"]: row
            for row in rows
            if (row["meeting_date"], row["meeting_time"]) == identity
        }
        status = (
            "ambiguous"
            if duplicate_schedule or len(matches) > 1
            else "matched" if matches else "not_found"
        )
        presentation.pop("archive_recording", None)
        if status == "matched":
            row = next(iter(matches.values()))
            presentation["archive_recording"] = {
                "official_url": row["url"],
                "title": row["title"],
                "meeting_date": row["meeting_date"],
                "meeting_time": row["meeting_time"],
                "source_url": FEED_URL,
                "checked_at": checked_at,
            }
    presentation["archive_check"] = {
        "status": status,
        "checked_at": checked_at,
        "source_url": FEED_URL,
        "error_code": error,
    }
    metadata["presentation"] = presentation
    return metadata, status


def refresh_recordings(database, as_of, *, client=None, checked_at=None):
    """Caller holds civic_refresh.writer_lock; update presentation only, not facts."""
    if not isinstance(as_of, date) or isinstance(as_of, datetime):
        raise ValueError("Choose a calendar date for the recording check.")
    checked_at = _timestamp(checked_at) or datetime.now(timezone.utc).isoformat()
    report = {
        "status": "not_run",
        "documents": 0,
        "checked_meetings": 0,
        "matched": 0,
        "unmatched": 0,
        "ambiguous": 0,
        "checked_at": checked_at,
        "error_code": None,
    }
    try:
        sources = _meetings(database, as_of)
        if not sources:
            return report
        rows, error = [], None
        try:
            rows = fetch_archive(client=client)
        except ArchiveError as failure:
            error = failure.code
        report.update(
            status="error" if error else "ok",
            error_code=error,
            checked_meetings=len(sources),
        )
        with closing(
            sqlite3.connect(
                Path(database).resolve().as_uri() + "?mode=rw", uri=True, timeout=5
            )
        ) as connection:
            with connection:
                for source in sources:
                    metadata, state = _patch(
                        source,
                        rows,
                        checked_at,
                        error,
                        sum(_identity(other) == _identity(source) for other in sources)
                        > 1,
                    )
                    cursor = connection.execute(
                        "UPDATE civic_sources SET metadata=? "
                        "WHERE source_id=? AND content_hash=? AND version=?",
                        (
                            json.dumps(metadata, sort_keys=True),
                            source["source_id"],
                            source["content_hash"],
                            source["version"],
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise ArchiveError()
                    if state in {"matched", "not_found", "ambiguous"}:
                        key = "unmatched" if state == "not_found" else state
                        report[key] += 1
        report["documents"] = report["matched"]
    except (ArchiveError, OSError, ValueError, sqlite3.Error):
        report.update(status="error", error_code="invalid_response", documents=0)
    return report
