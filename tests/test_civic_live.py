"""Synthetic cache/worker contracts; no upstream or model requests are made."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os

import pytest

from app import civic_live as live
from app import civic_refresh
from app.civic_live_http import LiveSourceError

NOW = datetime(2026, 11, 30, 23, 0, tzinfo=timezone.utc)
PRIVATE = "unit_test_private_census_placeholder"
SOURCE_FIELDS = {
    "status",
    "message",
    "available",
    "as_of",
    "source_updated_at",
    "fetched_at",
    "last_attempt_at",
    "source_url",
    "publication_cadence",
    "check_interval",
    "data",
}


def _metric(estimate, moe):
    return {
        "estimate": estimate,
        "moe": moe,
        "estimate_annotation": None,
        "moe_annotation": None,
    }


def _payloads():
    """Deliberately small invented values, not asserted real-world observations."""
    weather_time = NOW.isoformat()
    data = {
        "treasury": {
            "record_date": "2026-11-27",
            "total_usd": "100.30",
            "held_by_public_usd": "80.20",
            "intragovernmental_usd": "20.10",
        },
        "world_debt": {
            "year": 2025,
            "ratio_pct_gdp": "94",
            "classification": "estimate",
            "vintage": "World Economic Outlook (October 2026)",
            "definition": "ignored; app supplies its fixed definition",
            "forecast": {
                "year": 2026,
                "ratio_pct_gdp": "94.6",
                "classification": "projection",
            },
        },
        "census": {
            "year": 2025,
            "cities": [
                {
                    "name": name,
                    "geoid": "34" + place,
                    "population": _metric("300000", "1000"),
                    "median_household_income": _metric("65000", "1500"),
                    "poverty_pct": _metric("22.5", "2.1"),
                    "poverty_universe": _metric("290000", "1200"),
                }
                for name, place in zip(
                    live.civic_live_economy.CITIES, live.civic_live_economy.PLACES
                )
            ],
        },
        "weather": {
            "current": {
                "as_of": weather_time,
                "temperature_f": "45.2",
                "apparent_temperature_f": "40.1",
                "weather_code": 0,
                "condition": "ignored",
                "scene": "ignored",
                "is_day": False,
                "wind_mph": "5",
                "precipitation_in": "0",
            },
            "forecast": [
                {
                    "date": (NOW.date() + timedelta(days=index)).isoformat(),
                    "condition": "Clear sky",
                    "scene": "sunny",
                    "high_f": "50",
                    "low_f": "35",
                    "rain_chance_pct": "0",
                }
                for index in (1, 2, 3)
            ],
        },
        "council": {
            "recent_ids": ["newark-meeting-10"],
            "upcoming_ids": ["newark-meeting-20"],
            "agenda_ids": ["newark-agenda-100"],
            "window_start": "2026-11-30",
            "window_end": "2027-02-28",
            "load": {"inserted": 1, "updated": 0, "unchanged": 2},
        },
    }
    return {
        identifier: {
            "as_of": (
                "2025"
                if identifier in ("world_debt", "census")
                else (
                    weather_time
                    if identifier == "weather"
                    else "2026-11-27" if identifier == "treasury" else "2026-11-30"
                )
            ),
            "source_updated_at": None,
            "source_url": "https://private.invalid/?key=" + PRIVATE,
            "data": values,
        }
        for identifier, values in data.items()
    }


@pytest.fixture
def providers(monkeypatch):
    monkeypatch.setenv("CENSUS_API_KEY", "")
    monkeypatch.delenv("CIVIC_LIVE_SCHEDULE", raising=False)
    payloads, calls, failures = _payloads(), [], {}

    def result(identifier, arguments):
        calls.append((identifier, arguments))
        if identifier in failures:
            raise failures[identifier]
        return deepcopy(payloads[identifier])

    for identifier, module, name in (
        ("treasury", live.civic_live_economy, "fetch_treasury"),
        ("census", live.civic_live_economy, "fetch_census"),
        ("world_debt", live.civic_live_world, "fetch_world_debt"),
        ("weather", live.civic_live_weather, "fetch_weather"),
    ):
        monkeypatch.setattr(
            module,
            name,
            lambda _identifier=identifier, **kwargs: result(_identifier, kwargs),
        )
    monkeypatch.setattr(
        live.civic_live_council,
        "fetch_council",
        lambda database, **kwargs: result("council", {"database": database, **kwargs}),
    )
    return payloads, calls, failures


def _cache(database):
    return database.with_name("civic-live.json")


def test_snapshot_missing_runtime_does_not_write_or_fetch(tmp_path, providers):
    database = tmp_path / "not-created" / "civic.sqlite3"
    result = live.snapshot(database, now=NOW)
    assert not database.parent.exists()
    assert not providers[1]
    assert result["coverage"] == live.EMPTY_COVERAGE
    assert result["schedule_configured"] is False
    assert set(result["sources"]) == set(live.MANIFEST)
    for source in result["sources"].values():
        assert set(source) == SOURCE_FIELDS
        assert source["status"] == "unavailable"
        assert source["available"] is False
        assert source["data"] == {}


def test_worker_persists_allowlisted_public_values_and_fixed_links(tmp_path, providers):
    payloads, calls, _failures = providers
    for payload in payloads.values():
        payload["api_key"] = PRIVATE
        payload["data"]["private_extra"] = {"key": PRIVATE}
    payloads["census"]["data"]["cities"][0]["population"]["private_extra"] = PRIVATE
    payloads["world_debt"]["data"]["forecast"]["private_extra"] = PRIVATE
    payloads["weather"]["data"]["current"]["private_extra"] = PRIVATE
    payloads["weather"]["data"]["forecast"][0]["private_extra"] = PRIVATE
    database = tmp_path / "civic.sqlite3"
    result = live.refresh(database, now=NOW, census_key=PRIVATE)
    assert result["status"] == "ok"
    assert result["updated_ids"] == list(live.MANIFEST)
    assert result["failed_ids"] == []
    assert len(calls) == 5
    assert not database.exists()  # mocked council does not import a corpus
    serialized = _cache(database).read_text()
    assert PRIVATE not in serialized
    assert "private.invalid" not in serialized
    assert "private_extra" not in serialized
    assert len(serialized.encode()) < live.MAX_BYTES
    if os.name != "nt":
        assert _cache(database).stat().st_mode & 0o777 == 0o600
    snapshot = live.snapshot(database, now=NOW)
    for identifier, source in snapshot["sources"].items():
        assert set(source) == SOURCE_FIELDS
        assert source["source_url"] == live.MANIFEST[identifier][2]
        assert source["status"] == "ok"
    assert snapshot["sources"]["world_debt"]["data"]["classification"] == "estimate"
    assert snapshot["sources"]["weather"]["data"]["current"]["scene"] == "clear-night"
    assert (
        snapshot["sources"]["census"]["data"]["cities"][0]["poverty_pct"]["moe"]
        == "2.1"
    )
    assert (
        next(
            arguments["key"]
            for identifier, arguments in calls
            if identifier == "census"
        )
        == PRIVATE
    )
    assert all(
        "key" not in arguments
        for identifier, arguments in calls
        if identifier != "census"
    )


def test_only_clock_change_keeps_revision_and_mtime_stable(tmp_path, providers):
    database = tmp_path / "civic.sqlite3"
    live.refresh(database, now=NOW)
    before = _cache(database).stat().st_mtime_ns
    one = live.snapshot(database, now=NOW)
    two = live.snapshot(database, now=NOW + timedelta(seconds=30))
    assert one["server_now"] != two["server_now"]
    assert one["revision"] == two["revision"]
    assert _cache(database).stat().st_mtime_ns == before
    assert len(providers[1]) == 5


@pytest.mark.parametrize("identifier", list(live.MANIFEST))
def test_each_provider_ttl_uses_last_attempt(tmp_path, providers, identifier):
    database = tmp_path / "civic.sqlite3"
    live.refresh(database, source_ids=[identifier], now=NOW)
    interval = live.MANIFEST[identifier][0]
    before = _cache(database).read_bytes()
    skipped = live.refresh(
        database, source_ids=[identifier], now=NOW + timedelta(seconds=interval - 1)
    )
    assert skipped["skipped_ids"] == [identifier]
    assert skipped["updated_ids"] == []
    assert _cache(database).read_bytes() == before
    assert len(providers[1]) == 1
    due = live.refresh(
        database, source_ids=[identifier], now=NOW + timedelta(seconds=interval)
    )
    assert due["updated_ids"] == [identifier]
    assert len(providers[1]) == 2


@pytest.mark.parametrize("identifier", list(live.MANIFEST))
def test_saved_data_becomes_stale_without_network(tmp_path, providers, identifier):
    database = tmp_path / "civic.sqlite3"
    live.refresh(database, source_ids=[identifier], now=NOW)
    overdue = NOW + timedelta(seconds=live.MANIFEST[identifier][1] + 1)
    result = live.snapshot(database, now=overdue)["sources"][identifier]
    assert result["status"] == "stale"
    assert result["available"] is True
    assert result["fetched_at"] == NOW.isoformat()
    assert len(providers[1]) == 1


def test_weather_model_age_can_be_stale_despite_recent_fetch(tmp_path, providers):
    database = tmp_path / "civic.sqlite3"
    old = (NOW - timedelta(hours=3, seconds=1)).isoformat()
    providers[0]["weather"]["as_of"] = old
    providers[0]["weather"]["data"]["current"]["as_of"] = old
    result = live.refresh(database, source_ids=["weather"], now=NOW)
    assert result["snapshot"]["sources"]["weather"]["status"] == "stale"


def test_failure_retains_last_success_and_throttles_error_rechecks(tmp_path, providers):
    database = tmp_path / "civic.sqlite3"
    first = live.refresh(database, source_ids=["treasury"], now=NOW)["snapshot"][
        "sources"
    ]["treasury"]
    providers[2]["treasury"] = RuntimeError("https://private.invalid/?key=" + PRIVATE)
    failed_at = NOW + timedelta(hours=1)
    result = live.refresh(database, source_ids=["treasury"], now=failed_at)
    source = result["snapshot"]["sources"]["treasury"]
    assert result["status"] == "error"
    assert source["status"] == "stale" and source["available"]
    assert source["data"] == first["data"]
    assert source["as_of"] == first["as_of"]
    assert source["fetched_at"] == first["fetched_at"]
    assert source["last_attempt_at"] == failed_at.isoformat()
    assert PRIVATE not in json.dumps(result)
    retry = live.refresh(
        database, source_ids=["treasury"], now=failed_at + timedelta(seconds=1)
    )
    assert retry["status"] == "error"  # a skipped failed source is not all-clear
    assert retry["skipped_ids"] == ["treasury"]
    assert len(providers[1]) == 2


def test_failures_are_independent_and_error_codes_are_static(tmp_path, providers):
    database = tmp_path / "civic.sqlite3"
    error = LiveSourceError("rate_limited")
    error.args = (PRIVATE,)
    providers[2]["weather"] = error
    result = live.refresh(database, now=NOW)
    assert result["status"] == "partial"
    assert result["failed_ids"] == ["weather"]
    assert len(result["updated_ids"]) == 4
    assert result["snapshot"]["sources"]["weather"]["status"] == "error"
    assert (
        result["snapshot"]["sources"]["weather"]["message"]
        == live.ERRORS["rate_limited"]
    )
    assert PRIVATE not in _cache(database).read_text()


def test_census_new_private_key_retries_before_daily_ttl(
    tmp_path, providers, monkeypatch
):
    database = tmp_path / "civic.sqlite3"
    providers[2]["census"] = LiveSourceError("key_required")
    first = live.refresh(database, source_ids=["census"], now=NOW)
    assert first["snapshot"]["sources"]["census"]["status"] == "not_configured"
    skipped = live.refresh(
        database, source_ids=["census"], now=NOW + timedelta(seconds=1)
    )
    assert skipped["skipped_ids"] == ["census"]
    del providers[2]["census"]
    monkeypatch.setenv("CENSUS_API_KEY", PRIVATE)
    result = live.refresh(
        database, source_ids=["census"], now=NOW + timedelta(seconds=2)
    )
    assert result["updated_ids"] == ["census"]
    assert providers[1][-1][1]["key"] == PRIVATE
    assert PRIVATE not in _cache(database).read_text()


@pytest.mark.parametrize(
    "selected",
    [["unknown"], ["census", "../../.env"], "treasury", [{"key": PRIVATE}], [None]],
)
def test_forged_provider_selection_fails_before_calls_or_writes(
    tmp_path, providers, selected
):
    database = tmp_path / "new" / "civic.sqlite3"
    with pytest.raises(ValueError, match="Unknown live source selection"):
        live.refresh(database, source_ids=selected, now=NOW)
    assert not providers[1]
    assert not database.parent.exists()


@pytest.mark.parametrize(
    "body",
    [
        "not-json",
        "[]",
        '{"schema_version":2,"sources":{}}',
        '{"schema_version":1,"sources":[]}',
        " " * (live.MAX_BYTES + 1),
    ],
    ids=["invalid-json", "non-object", "unknown-schema", "invalid-sources", "oversize"],
)
def test_corrupt_oversized_or_unknown_cache_is_unavailable(tmp_path, providers, body):
    database = tmp_path / "civic.sqlite3"
    _cache(database).write_text(body)
    before = _cache(database).stat().st_mtime_ns
    result = live.snapshot(database, now=NOW)
    assert all(not source["available"] for source in result["sources"].values())
    assert _cache(database).stat().st_mtime_ns == before
    assert not providers[1]


@pytest.mark.parametrize(
    "identifier,field,value",
    [
        ("treasury", "total_usd", "NaN"),
        ("world_debt", "vintage", PRIVATE),
        ("world_debt", "classification", "observed"),
        ("council", "recent_ids", [PRIVATE]),
        ("census", "cities", []),
        ("weather", "forecast", []),
    ],
)
def test_invalid_normalized_payloads_never_publish(
    tmp_path, providers, identifier, field, value
):
    providers[0][identifier]["data"][field] = value
    result = live.refresh(tmp_path / "civic.sqlite3", source_ids=[identifier], now=NOW)
    source = result["snapshot"]["sources"][identifier]
    assert result["status"] == "error"
    assert source["message"] == live.ERRORS["invalid_response"]
    assert not source["available"]
    assert PRIVATE not in json.dumps(result)


def test_existing_cache_unknown_keys_urls_and_errors_are_not_exposed(
    tmp_path, providers
):
    database = tmp_path / "civic.sqlite3"
    live.refresh(database, now=NOW)
    raw = json.loads(_cache(database).read_text())
    raw["secret"] = PRIVATE
    raw["sources"][PRIVATE] = {"payload": PRIVATE}
    raw["sources"]["treasury"]["error_code"] = PRIVATE
    for entry in raw["sources"].values():
        if isinstance(entry.get("payload"), dict):
            entry["payload"]["source_url"] = "https://private.invalid/?key=" + PRIVATE
            entry["payload"]["data"]["private"] = PRIVATE
    _cache(database).write_text(json.dumps(raw))
    result = live.snapshot(database, now=NOW)
    assert PRIVATE not in json.dumps(result)
    assert set(result["sources"]) == set(live.MANIFEST)
    assert all(source["available"] for source in result["sources"].values())
    live.refresh(database, force=True, now=NOW)
    assert PRIVATE not in _cache(database).read_text()


def test_census_annotations_do_not_turn_missing_values_into_zero(tmp_path, providers):
    metric = providers[0]["census"]["data"]["cities"][0]["population"]
    metric.update(
        estimate=None, estimate_annotation="N", moe=None, moe_annotation="*****"
    )
    source = live.refresh(tmp_path / "civic.sqlite3", source_ids=["census"], now=NOW)[
        "snapshot"
    ]["sources"]["census"]
    assert source["data"]["cities"][0]["population"] == metric
    metric["estimate_annotation"] = PRIVATE
    failed = live.refresh(
        tmp_path / "other" / "civic.sqlite3", source_ids=["census"], now=NOW
    )
    assert not failed["snapshot"]["sources"]["census"]["available"]
    assert PRIVATE not in json.dumps(failed)


def test_malformed_census_metric_does_not_hide_other_cached_sources(
    tmp_path, providers
):
    database = tmp_path / "civic.sqlite3"
    live.refresh(database, now=NOW)
    raw = json.loads(_cache(database).read_text())
    raw["sources"]["census"]["payload"]["data"]["cities"][0]["population"] = []
    _cache(database).write_text(json.dumps(raw))
    result = live.snapshot(database, now=NOW)
    assert not result["sources"]["census"]["available"]
    assert result["sources"]["weather"]["available"]
    assert result["sources"]["treasury"]["available"]
    assert len(providers[1]) == 5


def test_census_definitions_are_rebuilt_from_constants_and_validated_year(
    tmp_path, providers
):
    database = tmp_path / "civic.sqlite3"
    providers[0]["census"]["data"]["definitions"] = {"population": PRIVATE}
    result = live.refresh(database, source_ids=["census"], now=NOW)
    definitions = result["snapshot"]["sources"]["census"]["data"]["definitions"]
    assert (
        definitions["population"]
        == "ACS total population estimate; not a current headcount."
    )
    assert (
        definitions["median_household_income"]
        == "Household median, in 2025 inflation-adjusted US dollars."
    )
    assert "90% confidence" in definitions["moe"]
    assert PRIVATE not in _cache(database).read_text()


def test_shared_writer_lock_prevents_any_provider_call(tmp_path, providers):
    database = tmp_path / "civic.sqlite3"
    with civic_refresh.writer_lock(database):
        result = live.refresh(database, now=NOW)
    assert result["status"] == "busy"
    assert result["updated_ids"] == []
    assert not providers[1]
    assert not _cache(database).exists()


def test_atomic_storage_failure_keeps_original_and_reports_no_updates(
    tmp_path, providers, monkeypatch
):
    database = tmp_path / "civic.sqlite3"
    live.refresh(database, source_ids=["treasury"], now=NOW)
    before = _cache(database).read_bytes()

    def denied(_source, _target):
        raise OSError(PRIVATE)

    monkeypatch.setattr(live.os, "replace", denied)
    result = live.refresh(database, force=True, now=NOW + timedelta(minutes=1))
    assert result["status"] == "error"
    assert result["message"] == live.MESSAGES["storage"]
    assert result["updated_ids"] == []
    assert _cache(database).read_bytes() == before
    assert not list(tmp_path.glob(".civic-live-*"))
    assert PRIVATE not in json.dumps(result)


@pytest.mark.parametrize("kind", ["cache", "parent", "database"])
def test_symlink_paths_are_rejected_without_touching_target(tmp_path, providers, kind):
    target = tmp_path / "actual"
    target.mkdir()
    database = tmp_path / "runtime" / "civic.sqlite3"
    database.parent.mkdir()
    target_file = target / "sentinel"
    target_file.write_text("unchanged")
    try:
        if kind == "parent":
            database.parent.rmdir()
            database.parent.symlink_to(target, target_is_directory=True)
        elif kind == "cache":
            _cache(database).symlink_to(target_file)
        else:
            database.symlink_to(target_file)
    except OSError:
        pytest.skip("OS does not allow symlinks for this test account")
    result = live.refresh(database, now=NOW)
    assert result["status"] == "error"
    assert not providers[1]
    assert target_file.read_text() == "unchanged"
    assert all(
        not source["available"]
        for source in live.snapshot(database, now=NOW)["sources"].values()
    )


def test_other_private_runtime_files_are_unchanged(tmp_path, providers):
    names = (
        "auth.sqlite3",
        "briefings.sqlite3",
        "civic-refresh.json",
        "budget-reviewed.json",
    )
    for index, name in enumerate(names):
        (tmp_path / name).write_bytes(bytes([index]) * 20)
    before = {
        name: ((tmp_path / name).read_bytes(), (tmp_path / name).stat().st_mtime_ns)
        for name in names
    }
    live.refresh(tmp_path / "civic.sqlite3", now=NOW)
    for name, original in before.items():
        assert (
            (tmp_path / name).read_bytes(),
            (tmp_path / name).stat().st_mtime_ns,
        ) == original
    assert sorted(path.name for path in tmp_path.glob("*.sqlite3")) == [
        "auth.sqlite3",
        "briefings.sqlite3",
    ]


def test_corrupt_corpus_does_not_hide_successful_other_cards(tmp_path, providers):
    database = tmp_path / "civic.sqlite3"
    database.write_text("not-a-database")
    result = live.refresh(database, source_ids=["treasury"], now=NOW)
    assert result["snapshot"]["sources"]["treasury"]["available"]
    assert result["snapshot"]["coverage"] == live.EMPTY_COVERAGE
    assert database.read_text() == "not-a-database"


def test_schedule_is_explicit_declaration_and_changes_revision(
    tmp_path, providers, monkeypatch
):
    database = tmp_path / "civic.sqlite3"
    one = live.snapshot(database, now=NOW)
    monkeypatch.setenv("CIVIC_LIVE_SCHEDULE", "enabled")
    two = live.snapshot(database, now=NOW)
    assert two["schedule_configured"] is True
    assert one["revision"] != two["revision"]
    assert (
        live.snapshot(database, now=NOW, schedule_configured=False)[
            "schedule_configured"
        ]
        is False
    )


def test_coverage_uses_active_ids_but_exposes_only_public_card_fields(
    tmp_path, providers, monkeypatch
):
    database = tmp_path / "civic.sqlite3"
    seen = []
    public = {
        "source_id": "newark-meeting-20",
        "title": "Synthetic scheduled meeting",
        "url": "https://webapi.legistar.com/v1/newark/events/20",
        "fetched_at": NOW.isoformat(),
        "version": 2,
        "private": PRIVATE,
        "metadata": {
            "kind": "meeting",
            "meeting_date": "2026-12-02",
            "meeting_time": "TBD",
            "private": PRIVATE,
        },
    }

    def coverage(_database, source_data=None, **_kwargs):
        seen.append(source_data)
        return {
            "meeting_count": 2,
            "agenda_count": 1,
            "agenda_items": [public],
            "next_meeting": public,
            "private": PRIVATE,
        }

    monkeypatch.setattr(live.civic_live_council, "coverage", coverage)
    result = live.refresh(database, source_ids=["council"], now=NOW)
    assert seen[-1]["upcoming_ids"] == ["newark-meeting-20"]
    assert result["snapshot"]["coverage"]["next_meeting"]["version"] == 2
    assert PRIVATE not in json.dumps(result)
    public["url"] = "https://private.invalid/?key=" + PRIVATE
    assert live.snapshot(database, now=NOW)["coverage"]["next_meeting"] is None
