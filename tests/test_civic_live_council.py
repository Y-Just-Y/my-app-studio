"""Controlled recent/upcoming feeds and read-only next-meeting coverage checks."""

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest

from app import civic_ai, civic_briefings, civic_etl, civic_refresh, civic_store
from app import civic_live_council as council
from app.civic_live_http import LiveSourceError

DAY = date(2026, 11, 30)
NOW = datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)  # November 30 in Newark.


@pytest.fixture(autouse=True)
def no_models(monkeypatch):
    """Council fetch/coverage can never spend model or embedding credits."""
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("CIVIC_AI_ENABLED", "0")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Council source operations must not invoke a model.")

    monkeypatch.setattr(civic_ai, "_request", forbidden)
    monkeypatch.setattr(civic_ai, "generate_answer", forbidden)
    monkeypatch.setattr(civic_ai, "embed_texts", forbidden)


def _event(identifier, day, *, time="12:30 PM", status="Final"):
    return {
        "EventId": identifier,
        "EventBodyName": "Municipal Council",
        "EventDate": day.isoformat() + "T00:00:00",
        "EventTime": time,
        "EventLocation": "Council Chamber",
        "EventAgendaStatusName": status,
        "EventInSiteURL": f"https://newark.legistar.com/MeetingDetail.aspx?LEGID={identifier}&GID=7",
    }


def _item(event_id, identifier, title="A public water infrastructure grant"):
    return {
        "EventItemId": identifier,
        "EventItemEventId": event_id,
        "EventItemTitle": title,
        "EventItemMatterType": "Resolution",
        "EventItemMatterId": identifier + 10000,
        "EventItemMatterFile": f"26-{identifier}",
        "EventItemMatterStatus": "Pending",
    }


def _client(
    *,
    recent=None,
    upcoming=None,
    agendas=None,
    future_status=200,
    page_status=200,
    wrong_fallback=False,
):
    recent = [_event(10, date(2026, 11, 24))] if recent is None else recent
    upcoming = (
        [_event(20, date(2026, 12, 2)), _event(21, date(2026, 12, 16))]
        if upcoming is None
        else upcoming
    )
    all_events = {row["EventId"]: row for row in recent + upcoming}
    agendas = (
        {identifier: [_item(identifier, identifier * 100)] for identifier in all_events}
        if agendas is None
        else agendas
    )
    requests = []

    def handler(request):
        requests.append(request)
        assert "key" not in request.url.params and "token" not in request.url.params
        if request.url.host == "newark.legistar.com":
            return httpx.Response(page_status, content=b"Controlled official page")
        assert request.url.host == "webapi.legistar.com"
        path = request.url.path
        if path.endswith("/events"):
            future = request.url.params["$orderby"] == "EventDate asc,EventId asc"
            assert request.url.params["$top"] == ("3" if future else "5")
            assert (
                "EventBodyName eq 'Municipal Council'" in request.url.params["$filter"]
            )
            return httpx.Response(
                future_status if future else 200, json=upcoming if future else recent
            )
        if path.endswith("/eventitems"):
            assert request.url.params["$top"] == "100"
            return httpx.Response(200, json=agendas.get(int(path.split("/")[-2]), []))
        if "/eventitems/" in path:
            identifier = int(path.split("/")[-1])
            return httpx.Response(
                200,
                json=next(
                    row
                    for rows in agendas.values()
                    for row in rows
                    if row["EventItemId"] == identifier
                ),
            )
        record = all_events[int(path.split("/")[-1])]
        return httpx.Response(
            200,
            json={**record, "EventId": 999 if wrong_fallback else record["EventId"]},
        )

    return httpx.Client(transport=httpx.MockTransport(handler)), requests


def _import(path, *, upcoming=None, recent=None):
    client, requests = _client(upcoming=upcoming, recent=recent)
    with client:
        result = council.fetch_council(path, client=client, now=NOW)
    return result, requests


def test_upcoming_scope_is_inclusive_bounded_sorted_and_keeps_only_selected_topics():
    events = [
        _event(22, DAY + timedelta(days=90)),
        _event(20, DAY),
        _event(21, date(2026, 12, 2)),
    ]
    agendas = {
        20: [
            _item(20, 200, "Housing personnel settlement"),
            _item(20, 201),
            _item(20, 202, "A public park grant"),
            _item(20, 203),
        ]
    }
    client, requests = _client(upcoming=events, agendas=agendas)
    with client:
        documents = civic_etl.fetch_upcoming_documents(DAY, client=client)
    meetings = [row for row in documents if row["metadata"]["kind"] == "meeting"]
    assert [row["metadata"]["event_id"] for row in meetings] == [20, 21, 22]
    assert [
        row["source_id"]
        for row in documents
        if row["metadata"]["kind"] == "agenda_item"
    ] == ["newark-agenda-201", "newark-agenda-202"]
    query = requests[0].url.params["$filter"]
    assert "EventDate ge datetime'2026-11-30T00:00:00'" in query
    assert "EventDate lt datetime'2027-03-01T00:00:00'" in query
    assert [
        request.url.path
        for request in requests
        if request.url.path.endswith("eventitems")
    ] == ["/v1/newark/events/20/eventitems"]


@pytest.mark.parametrize(
    "change", ["past", "too_far", "other_body", "duplicate", "too_many"]
)
def test_upcoming_rejects_scope_or_identity_errors(change):
    events = [_event(20, date(2026, 12, 2))]
    if change == "past":
        events[0]["EventDate"] = "2026-11-29T00:00:00"
    elif change == "too_far":
        events[0]["EventDate"] = "2027-03-01T00:00:00"
    elif change == "other_body":
        events[0]["EventBodyName"] = "A different board"
    elif change == "duplicate":
        events *= 2
    else:
        events = [_event(i, date(2026, 12, 2)) for i in range(20, 24)]
    client, _requests = _client(upcoming=events)
    with client, pytest.raises(civic_etl.CivicImportError):
        civic_etl.fetch_upcoming_documents(DAY, client=client)


def test_upcoming_agenda_identity_is_checked_even_with_a_working_source_page():
    client, _requests = _client(agendas={20: [_item(99, 200)]})
    with client, pytest.raises(civic_etl.CivicImportError, match="did not match"):
        civic_etl.fetch_upcoming_documents(DAY, client=client)


@pytest.mark.parametrize("wrong", [False, True])
def test_upcoming_original_link_fallback_still_requires_the_same_official_record(wrong):
    client, _requests = _client(page_status=410, wrong_fallback=wrong)
    with client:
        if wrong:
            with pytest.raises(civic_etl.CivicImportError, match="did not match"):
                civic_etl.fetch_upcoming_documents(DAY, client=client)
        else:
            docs = civic_etl.fetch_upcoming_documents(DAY, client=client)
            assert docs[0]["url"] == "https://webapi.legistar.com/v1/newark/events/20"
            assert (
                docs[-1]["url"]
                == "https://webapi.legistar.com/v1/newark/eventitems/2000"
            )


def test_combined_import_uses_ny_date_one_atomic_batch_and_the_existing_caller_lock(
    tmp_path,
):
    path = tmp_path / "civic.sqlite3"
    client, _requests = _client()
    with civic_refresh.writer_lock(path), client:
        result = council.fetch_council(path, client=client, now=NOW)
    assert result["as_of"] == "2026-11-30"
    assert result["data"]["window_end"] == "2027-02-28"
    assert result["data"]["recent_ids"] == ["newark-meeting-10"]
    assert result["data"]["upcoming_ids"] == ["newark-meeting-20", "newark-meeting-21"]
    assert result["data"]["agenda_ids"] == ["newark-agenda-1000", "newark-agenda-2000"]
    assert result["data"]["load"] == {"inserted": 5, "updated": 0, "unchanged": 0}
    assert result["source_updated_at"] is None
    assert result["source_url"] == civic_etl.CITY_CLERK_URL


def test_overlap_today_is_deduplicated_without_changing_old_recent_semantics(tmp_path):
    today = _event(20, DAY, time="6:30 PM")
    result, _requests = _import(
        tmp_path / "civic.sqlite3",
        recent=[today],
        upcoming=[today, _event(21, date(2026, 12, 2))],
    )
    assert result["data"]["recent_ids"] == ["newark-meeting-20"]
    assert result["data"]["upcoming_ids"] == ["newark-meeting-20", "newark-meeting-21"]
    assert result["data"]["load"]["inserted"] == 3


def test_failed_future_feed_preserves_public_sources_and_private_draft_snapshots(
    tmp_path,
):
    path, drafts = tmp_path / "civic.sqlite3", tmp_path / "briefings.sqlite3"
    _import(path)
    before = civic_store.snapshot(path)
    civic_briefings.initialize(drafts)
    token = str(uuid4())
    civic_briefings.reserve(
        drafts,
        "fixture-owner",
        {
            "request_token": token,
            "meeting_id": "newark-meeting-20",
            "mode": "source",
            "reviewer_username": "",
        },
    )
    identifier = civic_briefings.complete(
        drafts,
        "fixture-owner",
        token,
        {
            "owner_username": "fixture_owner",
            "reviewer_id": None,
            "reviewer_username": None,
            "title": "Saved fixture draft",
            "body": "Retained controlled source copy",
            "method": "source",
            "model": None,
            "sources": civic_store.list_chunks(path),
            "citation_ids": [],
        },
    )
    draft_before = civic_briefings.get_draft(drafts, identifier, "fixture-owner")
    client, _requests = _client(
        recent=[_event(11, date(2026, 11, 29))], future_status=503
    )
    with client, pytest.raises(LiveSourceError) as error:
        council.fetch_council(path, client=client, now=NOW)
    assert error.value.code == "unavailable"
    assert civic_store.snapshot(path) == before
    assert (
        civic_briefings.get_draft(drafts, identifier, "fixture-owner") == draft_before
    )


def test_current_ids_drive_next_selection_without_deleting_or_claiming_cancellation(
    tmp_path,
):
    path = tmp_path / "civic.sqlite3"
    report, _requests = _import(path)
    data = report["data"]
    assert (
        council.coverage(path, data, now=NOW)["next_meeting"]["source_id"]
        == "newark-meeting-20"
    )
    narrowed = {**data, "upcoming_ids": ["newark-meeting-21"]}
    assert (
        council.coverage(path, narrowed, now=NOW)["next_meeting"]["source_id"]
        == "newark-meeting-21"
    )
    assert (
        council.coverage(path, {**data, "upcoming_ids": []}, now=NOW)["next_meeting"]
        is None
    )
    old = civic_store.get_source(path, "newark-meeting-20")
    assert old is not None and old["metadata"]["agenda_status"] == "Final"


def test_coverage_keeps_only_agendas_for_active_meeting_ids(tmp_path):
    path = tmp_path / "civic.sqlite3"
    report, _requests = _import(path)
    data = report["data"]
    current = council.coverage(path, data, now=NOW)
    assert current["meeting_count"] == 3 and current["agenda_count"] == 2
    filtered = council.coverage(path, {**data, "recent_ids": []}, now=NOW)
    assert filtered["meeting_count"] == 2 and filtered["agenda_count"] == 1
    assert filtered["agenda_items"][0]["metadata"]["event_id"] == 20


@pytest.mark.parametrize(
    "day,offset", [(date(2027, 3, 14), "-04:00"), (date(2027, 11, 7), "-05:00")]
)
def test_verified_meeting_times_follow_new_york_dst(tmp_path, day, offset):
    start = datetime.combine(day - timedelta(days=1), datetime.min.time(), timezone.utc)
    client, _requests = _client(upcoming=[_event(20, day, time="6:30 PM")])
    with client:
        docs = civic_etl.fetch_upcoming_documents(
            day - timedelta(days=1), client=client
        )
    path = tmp_path / "civic.sqlite3"
    civic_store.upsert_documents(path, docs)
    selected = council.coverage(
        path, {"upcoming_ids": ["newark-meeting-20"]}, now=start
    )["next_meeting"]
    assert (
        selected["metadata"]["meeting_starts_at"]
        == day.isoformat() + "T18:30:00" + offset
    )


@pytest.mark.parametrize("same_day", [False, True])
def test_missing_time_never_becomes_an_invented_midnight_countdown(tmp_path, same_day):
    path = tmp_path / "civic.sqlite3"
    event = _event(20, DAY if same_day else date(2026, 12, 2), time=None)
    result, _requests = _import(path, upcoming=[event])
    selected = council.coverage(path, result["data"], now=NOW)["next_meeting"]
    if same_day:
        assert selected is None
    else:
        assert selected["metadata"]["meeting_starts_at"] is None


@pytest.mark.parametrize("status", ["Canceled", "Cancelled", "Not canceled"])
def test_only_explicit_cancellation_status_skips_a_meeting(tmp_path, status):
    path = tmp_path / "civic.sqlite3"
    result, _requests = _import(
        path,
        upcoming=[
            _event(20, date(2026, 12, 2), status=status),
            _event(21, date(2026, 12, 16)),
        ],
    )
    selected = council.coverage(path, result["data"], now=NOW)["next_meeting"]
    assert selected["source_id"] == (
        "newark-meeting-20" if status == "Not canceled" else "newark-meeting-21"
    )


def test_past_time_is_skipped_and_missing_storage_reads_do_not_create_files(tmp_path):
    path = tmp_path / "civic.sqlite3"
    assert council.coverage(path, now=NOW) == {
        "agenda_items": [],
        "meeting_count": 0,
        "agenda_count": 0,
        "next_meeting": None,
    }
    assert not path.exists()
    result, _requests = _import(
        path, upcoming=[_event(20, DAY, time="12:30 PM"), _event(21, date(2026, 12, 2))]
    )
    assert (
        council.coverage(path, result["data"], now=NOW)["next_meeting"]["source_id"]
        == "newark-meeting-21"
    )


def test_recent_import_retains_explicit_cancellation_after_upcoming_feed_drops_event(
    tmp_path,
):
    """A recent listing can retain cancellation even after leaving the upcoming feed."""
    path = tmp_path / "civic.sqlite3"
    canceled_event = {**_event(20, DAY), "EventCancelled": True}
    result, _requests = _import(path, recent=[canceled_event], upcoming=[])
    assert result["data"]["upcoming_ids"] == []
    assert civic_store.get_source(path, "newark-meeting-20")["metadata"]["cancelled"]
