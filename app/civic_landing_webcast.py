"""Cache explicit live council markers from Newark's public webcast listing."""

from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import httpx

from app.private_files import private_file

PUBLISHER = "https://newark.granicus.com/ViewPublisher.php?view_id=2"
MAX_PAGE_BYTES = 2_000_000
FRESH_FOR = timedelta(minutes=12)
LIVE_LABELS = {"in progress", "live", "watch live", "live now"}
COUNCIL_TITLE = re.compile(r"^(?:Newark )?Municipal Council\b", re.I)


class _UpcomingRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = False
        self.depth = 0
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table" and (self.depth or dict(attrs).get("id") == "upcoming"):
            self.found = True
            self.depth += 1
        elif self.depth == 1 and tag == "tr":
            self.row = []
        elif self.row is not None and self.depth == 1 and tag in ("td", "th"):
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None and self.depth == 1:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == "table" and self.depth:
            self.depth -= 1
        elif self.depth == 1 and tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join(" ".join(self.cell).split()))
            self.cell = None
        elif self.depth == 1 and tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row, self.cell = None, None


def live_title(markup):
    """A scheduled time or an archived video link can never establish live status."""
    parser = _UpcomingRows()
    parser.feed(markup)
    if not parser.found or parser.depth:
        raise ValueError("The official webcast listing could not be identified.")
    for row in parser.rows:
        if (
            row
            and COUNCIL_TITLE.match(row[0])
            and any(cell.casefold() in LIVE_LABELS for cell in row[1:])
        ):
            return row[0][:160]
    return None


def _path(database):
    return Path(database).with_name("civic-webcast-status.json")


def read(database, now):
    """Render only fresh cached checks, with no upstream request on page visits."""
    path = _path(database)
    if not path.is_file() or path.is_symlink():
        return None
    try:
        if path.stat().st_size > 1024:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        checked = datetime.fromisoformat(data["checked_at"])
        if checked.tzinfo is None or not timedelta(0) <= now - checked <= FRESH_FOR:
            return None
        title = data["title"]
        if title is not None and (
            not isinstance(title, str)
            or len(title) > 160
            or not COUNCIL_TITLE.match(title)
        ):
            return None
        return {"title": title, "checked_at": checked}
    except (OSError, TypeError, ValueError, KeyError):
        return None


def _fetch_title():
    with httpx.stream("GET", PUBLISHER, timeout=8, follow_redirects=False) as response:
        response.raise_for_status()
        if "text/html" not in response.headers.get("content-type", ""):
            raise ValueError("Expected the official webcast page.")
        data = bytearray()
        for block in response.iter_bytes():
            data.extend(block)
            if len(data) > MAX_PAGE_BYTES:
                raise ValueError("The official webcast page exceeded the size limit.")
        return live_title(data.decode("utf-8"))


def refresh(database):
    """Run with the existing public-data timer. Keep the last dated check on failure."""
    path = _path(database)
    try:
        now = datetime.now(timezone.utc)
        previous = read(database, now)
        if previous and now - previous["checked_at"] < timedelta(minutes=4):
            return
        value = {"checked_at": now.isoformat(), "title": _fetch_title()}
        with NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, prefix=".webcast-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream)
        try:
            private_file(temporary)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    except (httpx.HTTPError, OSError, ValueError):
        return
