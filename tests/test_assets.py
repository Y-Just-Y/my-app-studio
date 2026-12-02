"""Asset versions follow current file bytes; HTTP renders use those versions."""

import hashlib
import os
import re
from urllib.parse import parse_qs, urlsplit

import pytest

from app import assets


def test_asset_version_changes_with_bytes_even_when_path_size_and_mtime_match(
    tmp_path, monkeypatch
):
    static = tmp_path / "static"
    static.mkdir()
    stylesheet = static / "theme.css"
    stylesheet.write_bytes(b"body{color:navy}")
    monkeypatch.setattr(assets, "STATIC_ROOT", static)
    original = stylesheet.stat()
    before = assets.asset_url("theme.css")
    stylesheet.write_bytes(b"body{color:blue}")
    os.utime(stylesheet, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert stylesheet.stat().st_size == original.st_size
    assert stylesheet.stat().st_mtime_ns == original.st_mtime_ns
    after = assets.asset_url("theme.css")
    assert before != after and urlsplit(before).path == urlsplit(after).path
    assert parse_qs(urlsplit(after).query)["v"] == [
        hashlib.sha256(stylesheet.read_bytes()).hexdigest()
    ]
    for invalid in ("../theme.css", "/theme.css", "https://example.com/a.css"):
        with pytest.raises(ValueError):
            assets.asset_url(invalid)
    if os.name != "nt":
        (static / "linked.css").symlink_to(stylesheet)
        with pytest.raises(ValueError):
            assets.asset_url("linked.css")


def test_rendered_versioned_asset_urls_serve_the_current_files(client):
    observed = set()
    for page in ("/portfolio", "/briefings", "/briefings/published", "/ask", "/"):
        response = client.get(page)
        assert response.status_code == 200
        urls = re.findall(r'(?:href|src)="(/static/[^"\s]+)"', response.text)
        assert urls
        for url in urls:
            parsed = urlsplit(url)
            name = parsed.path.removeprefix("/static/")
            expected = (assets.STATIC_ROOT / name).read_bytes()
            assert parse_qs(parsed.query).get("v") == [
                hashlib.sha256(expected).hexdigest()
            ]
            if name not in observed:
                asset = client.get(url)
                assert asset.status_code == 200 and asset.content == expected
            observed.add(name)
    assert {"portfolio.css", "briefings.css", "civic.js"} <= observed
