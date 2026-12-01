"""Public HTTP reads cannot trigger ingestion or expose worker configuration."""

from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient
import pytest

from app import civic_live
from app.main import create_app


@pytest.mark.parametrize("path", ["/", "/api/civic/live", "/live-dashboard"])
def test_anonymous_reads_use_only_the_public_cache(settings, monkeypatch, path):
    """Even with a configured private key, a page read is a bounded cache read."""
    private = "route_test_private_placeholder"
    monkeypatch.setenv("CENSUS_API_KEY", private)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("A public read attempted ingestion.")

    monkeypatch.setattr(civic_live, "refresh", forbidden)
    for module, name in (
        (civic_live.civic_live_economy, "fetch_treasury"),
        (civic_live.civic_live_economy, "fetch_census"),
        (civic_live.civic_live_world, "fetch_world_debt"),
        (civic_live.civic_live_weather, "fetch_weather"),
        (civic_live.civic_live_council, "fetch_council"),
    ):
        monkeypatch.setattr(module, name, forbidden)
    application = create_app(settings)
    stamp = datetime.now(timezone.utc).isoformat()
    cache = application.state.civic_database.with_name("civic-live.json")
    cache.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "sources": {
                    "treasury": {
                        "fetched_at": stamp,
                        "last_attempt_at": stamp,
                        "error_code": None,
                        "private_extra": private,
                        "payload": {
                            "as_of": "2026-11-27",
                            "source_updated_at": None,
                            "source_url": "https://private.invalid/?key=" + private,
                            "data": {
                                "record_date": "2026-11-27",
                                "total_usd": "100.30",
                                "held_by_public_usd": "80.20",
                                "intragovernmental_usd": "20.10",
                                "private_extra": private,
                            },
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    original = cache.read_bytes()
    with TestClient(application, base_url=settings.origin) as browser:
        response = browser.get(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "connect-src 'self'" in response.headers["content-security-policy"]
    assert private not in response.text
    assert "private.invalid" not in response.text
    assert "private_extra" not in response.text
    assert cache.read_bytes() == original
    if path == "/api/civic/live":
        source = response.json()["sources"]["treasury"]
        assert source["status"] == "ok"
        assert source["data"]["total_usd"] == "100.30"
        assert source["source_url"] == civic_live.MANIFEST["treasury"][2]
    else:
        assert "$100.30" in response.text
        assert "Treasury record date 2026-11-27" in response.text
        assert "No verified IMF world reading is saved" in response.text
        assert "data-live-dashboard" in response.text
        if path == "/live-dashboard":
            assert "<script" not in response.text
            assert "<html" not in response.text


@pytest.mark.parametrize("path", ["/api/civic/live", "/live-dashboard"])
def test_public_read_routes_offer_no_refresh_mutation(client, path):
    """Visiting or posting to a source card never creates a refresh command."""
    response = client.post(path, json={"force": True, "source": "census"})
    assert response.status_code == 405
