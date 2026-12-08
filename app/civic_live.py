"""Read-only public snapshots and explicit, independently timed source refreshes."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
from urllib.parse import urlsplit

from app import civic_live_council, civic_live_economy, civic_live_weather
from app import civic_legistar_status, civic_live_world
from app.civic_live_http import ERRORS, LiveSourceError
from app.private_files import private_file

MAX_BYTES = 2_000_000
# IDs, intervals, public links and publication descriptions are application-owned.
MANIFEST = {
    "treasury": (
        3600,
        8 * 86400,
        civic_live_economy.TREASURY_SOURCE,
        "U.S. business days; prior-business-day values",
        "Every hour",
    ),
    "world_debt": (
        7 * 86400,
        30 * 86400,
        "https://data.imf.org/en/datasets/IMF.RES:WEO",
        "Semiannual WEO release; annual estimate",
        "Every week",
    ),
    "census": (
        86400,
        14 * 86400,
        civic_live_economy.CENSUS_SOURCE,
        "Annual ACS survey estimates",
        "Every day",
    ),
    "weather": (
        900,
        2700,
        "https://open-meteo.com/en/docs",
        "15-minute model time steps; upstream model updates vary",
        "Every 15 minutes",
    ),
    "council": (
        3600,
        10800,
        "https://www.newarknj.gov/166/Office-of-the-City-Clerk",
        "When the City changes its agenda records",
        "Every hour",
    ),
}
MESSAGES = {
    "ok": "The latest available reading was saved at the last successful check.",
    "stale": "The saved reading is overdue for a successful check.",
    "unavailable": "No saved reading is available yet.",
    "storage": "The public cache could not be saved. No cache update was recorded.",
    "busy": "Another civic refresh is running. This attempt was skipped.",
}
EMPTY_COVERAGE = {
    "agenda_items": [],
    "meeting_count": 0,
    "agenda_count": 0,
    "next_meeting": None,
}


def _now(value):
    value = value or datetime.now(timezone.utc)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _date(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Invalid date")
    return value


def _stamp(value, *, naive=False):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Invalid timestamp")
    parsed = datetime.fromisoformat(value)
    if not naive and parsed.utcoffset() is None:
        raise ValueError("Timestamp requires a timezone")
    return value


def _number(value, minimum=0, maximum=10**23, *, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or not re.fullmatch(
        r"-?\d{1,23}(?:\.\d{1,20})?", value
    ):
        raise ValueError("Invalid number")
    if not minimum <= Decimal(value) <= maximum:
        raise ValueError("Number out of range")
    return value


def _year(value):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1900 <= value <= 2200
    ):
        raise ValueError("Invalid year")
    return value


def _count(value):
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 10000:
        raise ValueError("Invalid count")
    return value


def _metric(value, *, percent=False):
    if not isinstance(value, dict):
        raise ValueError("Invalid Census metric")
    result = {}
    for field in ("estimate", "moe"):
        annotation = value.get(field + "_annotation")
        if annotation is not None and (
            not isinstance(annotation, str)
            or not re.fullmatch(r"(?:-|N|\(X\)|\*{2,5}|[\d,]+\+)", annotation)
        ):
            raise ValueError("Unknown Census annotation")
        result[field + "_annotation"] = annotation
        result[field] = (
            None
            if annotation
            else _number(
                value.get(field), maximum=100 if percent else 10**10, optional=True
            )
        )
    return result


def _data(identifier, data):  # pylint: disable=too-many-locals,too-many-branches
    """Rebuild known public fields; never recursively publish arbitrary cache keys."""
    if not isinstance(data, dict):
        raise ValueError("Invalid source data")
    if identifier == "treasury":
        result = {
            key: _number(data[key])
            for key in ("total_usd", "held_by_public_usd", "intragovernmental_usd")
        }
        result["record_date"] = _date(data["record_date"])
        if Decimal(result["total_usd"]) != Decimal(
            result["held_by_public_usd"]
        ) + Decimal(result["intragovernmental_usd"]):
            raise ValueError("Inconsistent debt components")
        return result
    if identifier == "world_debt":
        if data["classification"] != "estimate" or not re.fullmatch(
            r"World Economic Outlook \((?:April|October) \d{4}\)", data["vintage"]
        ):
            raise ValueError("Invalid WEO identity")
        result = {
            "year": _year(data["year"]),
            "ratio_pct_gdp": _number(data["ratio_pct_gdp"], maximum=500),
            "classification": "estimate",
            "vintage": data["vintage"],
            "definition": civic_live_world.DEFINITION,
            "forecast": None,
        }
        if data.get("forecast") is not None:
            forecast = data["forecast"]
            if (
                forecast["classification"] != "projection"
                or _year(forecast["year"]) <= result["year"]
            ):
                raise ValueError("Invalid projection")
            result["forecast"] = {
                "year": forecast["year"],
                "ratio_pct_gdp": _number(forecast["ratio_pct_gdp"], maximum=500),
                "classification": "projection",
            }
        return result
    if identifier == "census":
        year, cities = _year(data["year"]), data["cities"]
        if not isinstance(cities, list) or len(cities) != 3:
            raise ValueError("Invalid city coverage")
        result = []
        for city, name, place in zip(
            cities, civic_live_economy.CITIES, civic_live_economy.PLACES
        ):
            if city["name"] != name or city["geoid"] != "34" + place:
                raise ValueError("Invalid city identity")
            result.append(
                {
                    "name": name,
                    "geoid": "34" + place,
                    **{
                        metric: _metric(city[metric], percent=metric == "poverty_pct")
                        for metric in civic_live_economy.METRICS
                    },
                }
            )
        return {
            "year": year,
            "dataset": "ACS 1-year subject tables",
            "cities": result,
            "definitions": civic_live_economy.census_definitions(year),
        }
    if identifier == "council":
        result = {}
        for key in ("recent_ids", "upcoming_ids", "agenda_ids"):
            values = data[key]
            if (
                not isinstance(values, list)
                or len(values) > 12
                or any(
                    not isinstance(value, str)
                    or not re.fullmatch(r"newark-(?:meeting|agenda)-\d{1,15}", value)
                    for value in values
                )
            ):
                raise ValueError("Invalid council IDs")
            result[key] = values.copy()
        result.update({key: _date(data[key]) for key in ("window_start", "window_end")})
        result["load"] = {
            key: _count(data["load"][key])
            for key in ("inserted", "updated", "unchanged")
        }
        return result
    current = data["current"]
    code, daytime = current["weather_code"], current["is_day"]
    if (
        not isinstance(code, int)
        or isinstance(code, bool)
        or code not in civic_live_weather.WEATHER_CODES
        or not isinstance(daytime, bool)
    ):
        raise ValueError("Invalid weather condition")
    condition, scene = civic_live_weather.WEATHER_CODES[code]
    result = {
        "as_of": _stamp(current["as_of"]),
        "weather_code": code,
        "is_day": daytime,
        "condition": condition,
        "scene": "clear-night" if not daytime and code in (0, 1) else scene,
    }
    for key, minimum, maximum in (
        ("temperature_f", -100, 150),
        ("apparent_temperature_f", -120, 170),
        ("wind_mph", 0, 200),
        ("precipitation_in", 0, 20),
    ):
        result[key] = _number(current.get(key), minimum, maximum, optional=True)
    forecast = data["forecast"]
    if not isinstance(forecast, list) or len(forecast) != 3:
        raise ValueError("Invalid forecast")
    days = []
    for day in forecast:
        if (
            day["condition"],
            day["scene"],
        ) not in civic_live_weather.WEATHER_CODES.values():
            raise ValueError("Invalid forecast condition")
        days.append(
            {
                "date": _date(day["date"]),
                "condition": day["condition"],
                "scene": day["scene"],
                "high_f": _number(day.get("high_f"), -100, 150, optional=True),
                "low_f": _number(day.get("low_f"), -100, 150, optional=True),
                "rain_chance_pct": _number(
                    day.get("rain_chance_pct"), maximum=100, optional=True
                ),
            }
        )
    return {
        "current": result,
        "forecast": days,
        "timezone": "America/New_York",
        "location": "Newark, NJ",
        "attribution_url": "https://open-meteo.com/",
    }


def _payload(identifier, value):
    data = _data(identifier, value["data"])
    as_of = value["as_of"]
    if identifier in ("world_debt", "census"):
        if str(data["year"]) != as_of:
            raise ValueError("Mismatched reference year")
    elif identifier == "weather":
        _stamp(as_of)
        if as_of != data["current"]["as_of"]:
            raise ValueError("Mismatched weather time")
    else:
        _date(as_of)
    updated = value.get("source_updated_at")
    if updated is not None:
        _stamp(updated, naive=True)
    return {
        "as_of": as_of,
        "source_updated_at": updated,
        "source_url": MANIFEST[identifier][2],
        "data": data,
    }


def _path(database):
    database = Path(database).absolute()
    path = database.with_name("civic-live.json")
    for candidate in (database, path, *path.parents):
        if candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
            raise ValueError("Live cache requires ordinary runtime paths")
    return path


def _read(path):
    try:
        descriptor = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        )
        with os.fdopen(descriptor, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                return {}
            body = source.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                return {}
            raw = json.loads(body)
        if (
            not isinstance(raw, dict)
            or not isinstance(raw.get("schema_version"), int)
            or isinstance(raw.get("schema_version"), bool)
            or raw.get("schema_version") != 1
            or not isinstance(raw.get("sources"), dict)
        ):
            return {}
        entries = {}
        for identifier in MANIFEST:
            entry = raw["sources"].get(identifier)
            if not isinstance(entry, dict):
                continue
            try:
                cleaned = {
                    "payload": (
                        _payload(identifier, entry["payload"])
                        if entry.get("payload") is not None
                        else None
                    ),
                    "fetched_at": (
                        _stamp(entry["fetched_at"])
                        if entry.get("fetched_at") is not None
                        else None
                    ),
                    "last_attempt_at": _stamp(entry["last_attempt_at"]),
                    "error_code": (
                        entry.get("error_code")
                        if entry.get("error_code") in ERRORS
                        else None
                    ),
                }
                if bool(cleaned["payload"]) != bool(cleaned["fetched_at"]):
                    continue
                entries[identifier] = cleaned
            except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
                continue
        return entries
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        return {}


def _write(path, entries):
    body = json.dumps(
        {"schema_version": 1, "sources": entries}, sort_keys=True, allow_nan=False
    ).encode()
    if len(body) >= MAX_BYTES:
        raise ValueError("Cache size limit")
    descriptor, temporary = tempfile.mkstemp(prefix=".civic-live-", dir=path.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as target:
            target.write(body)
            target.flush()
            os.fsync(target.fileno())
        private_file(temporary)
        _path(path.with_name("civic.sqlite3"))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _source(identifier, entry, instant):
    interval, stale_after, url, cadence, label = MANIFEST[identifier]
    del interval
    payload = entry.get("payload")
    error = entry.get("error_code")
    state = "unavailable"
    if payload and entry.get("fetched_at"):
        old = instant - datetime.fromisoformat(entry["fetched_at"]) > timedelta(
            seconds=stale_after
        )
        if identifier == "weather":
            old |= instant - datetime.fromisoformat(payload["as_of"]) > timedelta(
                hours=3
            )
        state = "stale" if error or old else "ok"
    elif error:
        state = "not_configured" if error == "key_required" else "error"
    return {
        "status": state,
        "message": ERRORS[error] if error else MESSAGES[state],
        "available": bool(payload),
        "as_of": payload["as_of"] if payload else None,
        "source_updated_at": payload["source_updated_at"] if payload else None,
        "fetched_at": entry.get("fetched_at"),
        "last_attempt_at": entry.get("last_attempt_at"),
        "source_url": url,
        "publication_cadence": cadence,
        "check_interval": label,
        "data": payload["data"] if payload else {},
    }


def _record(value):
    """Council records are public; expose only fields used by these cards."""
    if not isinstance(value, dict):
        return None
    url = urlsplit(value.get("url", ""))
    if (
        url.scheme != "https"
        or url.hostname
        not in {"newark.legistar.com", "webapi.legistar.com", "www.newarknj.gov"}
        or url.username
        or url.password
    ):
        return None
    result = {
        key: value[key]
        for key in ("source_id", "title", "url", "fetched_at", "version")
    }
    result["metadata"] = {
        key: value["metadata"][key]
        for key in (
            "kind",
            "meeting_date",
            "meeting_date_display",
            "meeting_time",
            "meeting_starts_at",
            "location",
            "timezone",
        )
        if key in value["metadata"]
    }
    if any(
        item is not None and not isinstance(item, str)
        for item in result["metadata"].values()
    ):
        return None
    if not isinstance(result["title"], str) or len(result["title"]) > 500:
        return None
    _stamp(result["fetched_at"])
    _count(result["version"])
    return result


def snapshot(database, *, now=None, schedule_configured=None):
    """Read saved public data only: no upstream call, lock, directory or DB creation."""
    instant = _now(now)
    entries, coverage = {}, dict(EMPTY_COVERAGE)
    try:
        entries = _read(_path(database))
    except (OSError, ValueError):
        pass
    else:
        coverage = _coverage(database, entries, instant)
    result = {
        "sources": {
            identifier: _source(identifier, entries.get(identifier, {}), instant)
            for identifier in MANIFEST
        },
        "coverage": coverage,
        "legistar_status": civic_legistar_status.read(database, instant),
        "schedule_configured": (
            os.getenv("CIVIC_LIVE_SCHEDULE") == "enabled"
            if schedule_configured is None
            else bool(schedule_configured)
        ),
    }
    result["revision"] = hashlib.sha256(
        json.dumps(result, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    result["server_now"] = instant.isoformat()
    return result


def _coverage(database, entries, instant):
    try:
        coverage = civic_live_council.coverage(
            database,
            (
                entries.get("council", {}).get("payload", {}).get("data")
                if entries.get("council", {}).get("payload")
                else None
            ),
            now=instant,
        )
        return {
            "meeting_count": _count(coverage["meeting_count"]),
            "agenda_count": _count(coverage["agenda_count"]),
            "agenda_items": [
                record
                for row in coverage["agenda_items"][:5]
                if (record := _record(row))
            ],
            "next_meeting": _record(coverage["next_meeting"]),
        }
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        return dict(EMPTY_COVERAGE)


def _fetch(identifier, database, client, instant, key):
    arguments = {"client": client, "now": instant}
    if identifier == "council":
        return civic_live_council.fetch_council(database, **arguments)
    if identifier == "census":
        return civic_live_economy.fetch_census(key=key, **arguments)
    provider = {
        "treasury": civic_live_economy.fetch_treasury,
        "world_debt": civic_live_world.fetch_world_debt,
        "weather": civic_live_weather.fetch_weather,
    }[identifier]
    return provider(**arguments)


def refresh(  # pylint: disable=too-many-arguments,too-many-locals
    database, *, force=False, source_ids=None, now=None, clients=None, census_key=None
):
    """Explicit worker entry point; each source succeeds or fails independently."""
    # Importing the lock is deferred so a public snapshot never loads vector code.
    from app.civic_refresh import (  # pylint: disable=import-outside-toplevel
        RefreshBusy,
        writer_lock,
    )

    selected = list(MANIFEST) if source_ids is None else source_ids
    if not isinstance(selected, (list, tuple)) or any(
        not isinstance(identifier, str) or identifier not in MANIFEST
        for identifier in selected
    ):
        raise ValueError("Unknown live source selection")
    selected = list(dict.fromkeys(selected))
    instant, updated, skipped, failed = _now(now), [], [], []
    key = census_key if census_key is not None else os.getenv("CENSUS_API_KEY", "")
    try:
        path = _path(database)
        with writer_lock(database):
            path = _path(database)
            entries = _read(path)
            for identifier in selected:
                entry = entries.get(identifier, {})
                last_attempt = entry.get("last_attempt_at")
                elapsed = (
                    (instant - datetime.fromisoformat(last_attempt)).total_seconds()
                    if last_attempt
                    else None
                )
                key_added = (
                    identifier == "census"
                    and entry.get("error_code") == "key_required"
                    and bool(key)
                )
                if (
                    not force
                    and not key_added
                    and elapsed is not None
                    and 0 <= elapsed < MANIFEST[identifier][0]
                ):
                    skipped.append(identifier)
                    continue
                entry = {**entry, "last_attempt_at": instant.isoformat()}
                try:
                    payload = _payload(
                        identifier,
                        _fetch(
                            identifier,
                            database,
                            (clients or {}).get(identifier),
                            instant,
                            key,
                        ),
                    )
                    entry.update(
                        payload=payload, fetched_at=instant.isoformat(), error_code=None
                    )
                    updated.append(identifier)
                except LiveSourceError as error:
                    entry["error_code"] = (
                        error.code if error.code in ERRORS else "unavailable"
                    )
                    failed.append(identifier)
                except (KeyError, TypeError, ValueError, ArithmeticError):
                    entry["error_code"] = "invalid_response"
                    failed.append(identifier)
                except Exception:  # pylint: disable=broad-exception-caught
                    entry["error_code"] = "unavailable"
                    failed.append(identifier)
                entries[identifier] = entry
            if updated or failed:
                _write(path, entries)
        unhealthy = [
            identifier
            for identifier in selected
            if entries.get(identifier, {}).get("error_code")
        ]
        status = (
            "partial"
            if unhealthy and len(unhealthy) < len(selected)
            else "error" if unhealthy else "ok"
        )
        message = None
    except RefreshBusy:
        status, message, updated = "busy", MESSAGES["busy"], []
    except (OSError, ValueError):
        status, message, updated = "error", MESSAGES["storage"], []
    return {
        "status": status,
        "updated_ids": updated,
        "skipped_ids": skipped,
        "failed_ids": failed,
        "message": message,
        "snapshot": snapshot(database, now=instant),
    }
