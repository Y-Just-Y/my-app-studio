"""Pure presentation links from one saved meeting; never fetch or infer footage."""

from datetime import date, datetime
import html
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, unquote, urlencode, urlsplit, urlunsplit

from app import civic_meeting_archive

ARCHIVE_URL = "https://newark.granicus.com/ViewPublisher.php?view_id=2"
MISSING_RECORDING = "No recording link supplied in the saved official record."
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_NUMBER = re.compile(r"[1-9][0-9]{0,11}")
_GUID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")


def _text(value, maximum=300):
    if not isinstance(value, str) or len(value) > maximum:
        return None
    value = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", value)).split())
    return value or None


def _address(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2000:
        return None
    if any(ord(character) < 33 for character in value) or "\\" in value:
        return None
    try:
        parsed = urlsplit(value)
        decoded = unquote(parsed.path)
        invalid_origin = any(
            (
                parsed.scheme != "https",
                not parsed.hostname,
                parsed.port not in (None, 443),
            )
        )
        invalid_path = any(
            ("\\" in decoded, any(part in {".", ".."} for part in decoded.split("/")))
        )
        control_character = any(
            ord(character) < 33 for character in decoded + unquote(parsed.query)
        )
        if any(
            (
                invalid_origin,
                invalid_path,
                control_character,
                parsed.username,
                parsed.password,
                parsed.fragment,
            )
        ):
            return None
        return parsed
    except (ValueError, UnicodeError):
        return None


def _document_url(value):
    parsed = _address(value)
    if parsed is None:
        return None
    host, path = parsed.hostname, parsed.path
    allowed = False
    if host == "legistar1.granicus.com":
        allowed = path.startswith("/Newark/") and path.lower().endswith(".pdf")
    elif host in {"www.newarknj.gov", "newarknj.gov"}:
        allowed = bool(
            re.fullmatch(r"/DocumentCenter/View/[1-9][0-9]*(?:/[^/?]*)?", path)
        )
    elif host == "newark.legistar.com" and path.lower() == "/view.ashx":
        query = parse_qs(parsed.query, keep_blank_values=True)
        guid = query.get("GUID")
        valid_guid = guid is None or (len(guid) == 1 and _GUID.fullmatch(guid[0]))
        if (
            set(query) <= {"M", "ID", "GUID"}
            and query.get("M") in (["A"], ["M"])
            and _number_parameter(query, "ID")
            and valid_guid
        ):
            return urlunsplit(("https", host, path, parsed.query, ""))
    if allowed and not parsed.query:
        return urlunsplit(("https", host, path, "", ""))
    return None


def _number_parameter(query, key, default=None):
    values = query.get(key, [default] if default else [])
    return values[0] if len(values) == 1 and _NUMBER.fullmatch(values[0]) else None


def _video(value):
    parsed = _address(value)
    if parsed is None:
        return None
    query = parse_qs(parsed.query, keep_blank_values=True)
    host = parsed.hostname
    if host == "newark.granicus.com":
        if parsed.path == "/MediaPlayer.php":
            clip = _number_parameter(query, "clip_id")
            view = _number_parameter(query, "view_id", "2")
            meta = _number_parameter(query, "meta_id")
            valid_numbers = clip and view and (meta or "meta_id" not in query)
            valid_options = (
                "autostart" not in query or query["autostart"] == ["0"]
            ) and ("embed" not in query or query["embed"] == ["1"])
            if (
                set(query) <= {"clip_id", "view_id", "meta_id", "autostart", "embed"}
                and valid_numbers
                and valid_options
            ):
                identity = {"view_id": view, "clip_id": clip}
                official = {**identity, **({"meta_id": meta} if meta else {})}
                base = "https://newark.granicus.com/MediaPlayer.php?"
                return {
                    "url": base + urlencode(official),
                    "embed_url": base
                    + urlencode({**identity, "autostart": "0", "embed": "1"}),
                    "provider": "Granicus",
                }
        elif re.fullmatch(r"/player/clip/[1-9][0-9]{0,11}", parsed.path) and not query:
            url = "https://newark.granicus.com" + parsed.path
            return {"url": url, "embed_url": url, "provider": "Granicus"}
    identifier = None
    if host in {"www.youtube.com", "youtube.com"} and parsed.path == "/watch":
        if set(query) == {"v"} and len(query["v"]) == 1:
            identifier = query["v"][0]
    elif host == "youtu.be" and not query:
        identifier = parsed.path.removeprefix("/")
    if identifier and _VIDEO_ID.fullmatch(identifier):
        return {
            "url": "https://www.youtube.com/watch?v=" + identifier,
            "embed_url": "https://www.youtube-nocookie.com/embed/" + identifier,
            "provider": "YouTube",
        }
    return None


def presentation_metadata(event):
    """Optional API presentation fields cannot introduce an arbitrary player URL."""
    event = event if isinstance(event, dict) else {}
    visibility = _text(event.get("EventVideoStatus"), 40)
    public = bool(visibility and visibility.casefold() == "public")
    video = _video(event.get("EventVideoPath")) if public else None
    return {
        "agenda_url": _document_url(event.get("EventAgendaFile")),
        "minutes_url": _document_url(event.get("EventMinutesFile")),
        "minutes_status": _text(event.get("EventMinutesStatusName"), 80),
        "comment": _text(event.get("EventComment")),
        "video_url": video["url"] if video else None,
        "video_visibility": visibility,
    }


def _load_curated():
    """Load bounded, reviewed public configuration once, outside profile reads."""
    path = Path(__file__).parent / "data" / "meeting-media-links.json"
    try:
        if path.is_symlink() or path.stat().st_size > 16_000:
            return []
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("schema_version") != 1 or not isinstance(saved.get("links"), list):
            return []
        return saved["links"] if len(saved["links"]) <= 5 else []
    except (OSError, ValueError, AttributeError):
        return []


_CURATED_LINKS = _load_curated()


def _curated_video(source, metadata, visibility):
    if visibility and visibility.casefold() != "public":
        return None
    scheduled_time = _text(metadata.get("meeting_time"), 40)
    if not scheduled_time:
        return None
    scheduled_time = "".join(scheduled_time.split()).upper()
    for entry in _CURATED_LINKS:
        if not isinstance(entry, dict):
            continue
        if (
            entry.get("source_id") != source.get("source_id")
            or entry.get("meeting_date") != metadata.get("meeting_date")
            or entry.get("meeting_time") != scheduled_time
        ):
            continue
        video = _video(entry.get("official_url"))
        try:
            checked = date.fromisoformat(entry.get("checked_at"))
        except (TypeError, ValueError):
            continue
        if video:
            return video, checked.isoformat()
    return None


def _fetched(value):
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return value if parsed.tzinfo is not None else None
    except ValueError:
        return None


def for_source(source):
    """Revalidate only one caller-supplied saved meeting row, without any I/O."""
    if not isinstance(source, dict):
        return None
    metadata = source.get("metadata")
    if not isinstance(metadata, dict) or metadata.get("kind") != "meeting":
        return None
    saved = metadata.get("presentation")
    saved = saved if isinstance(saved, dict) else {}
    clean = presentation_metadata(
        {
            "EventAgendaFile": saved.get("agenda_url"),
            "EventMinutesFile": saved.get("minutes_url"),
            "EventMinutesStatusName": saved.get("minutes_status"),
            "EventComment": saved.get("comment"),
            "EventVideoPath": saved.get("video_url"),
            "EventVideoStatus": saved.get("video_visibility"),
        }
    )
    documents = [
        {"label": label, "url": clean[key]}
        for key, label in (
            ("agenda_url", "Official agenda file"),
            ("minutes_url", "Official minutes file"),
        )
        if clean[key]
    ]
    video = _video(clean["video_url"])
    link_origin, checked_at = ("official_api", None) if video else (None, None)
    visibility = clean["video_visibility"]
    if not video and (not visibility or visibility.casefold() == "public"):
        automatic = civic_meeting_archive.saved_recording(source)
        if automatic:
            video = _video(automatic["url"])
            link_origin, checked_at = "automatic_archive", automatic["checked_at"]
    if not video:
        curated = _curated_video(source, metadata, clean["video_visibility"])
        if curated:
            video, checked_at = curated
            link_origin = "reviewed_archive"
    return {
        "documents": documents,
        "minutes_status": clean["minutes_status"],
        "comment": clean["comment"],
        "video": video,
        "link_origin": link_origin,
        "link_checked_at": checked_at,
        "video_visibility": clean["video_visibility"],
        "archive_check": civic_meeting_archive.public_check(source),
        "archive_url": ARCHIVE_URL,
        "fetched_at": _fetched(source.get("fetched_at")),
        "message": MISSING_RECORDING,
    }
