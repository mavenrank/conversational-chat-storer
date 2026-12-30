"""One version, written once in VERSION.txt and shown the same everywhere."""

from __future__ import annotations

import json
import re

from fastapi.testclient import TestClient

from ccsweb.version import VERSION_FILE, version

ROOT = VERSION_FILE.parent


def test_version_txt_is_the_one_source():
    written = VERSION_FILE.read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", written)
    assert version() == written
    # The frontend's package.json mirrors it; bump both together.
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert package["version"] == written
    pyproject = (ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    assert 'dynamic = ["version"]' in pyproject and 'path = "../VERSION.txt"' in pyproject


def test_every_version_has_a_changelog_section():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{version()}] - " in changelog
    assert "## [Unreleased]" in changelog


def test_health_and_headers_report_it(monkeypatch):
    from ccsweb.api import routes
    from ccsweb.api.app import create_app
    from ccsweb.registry import Registry

    monkeypatch.setattr(routes, "_registry", Registry())
    client = TestClient(create_app(), client=("127.0.0.1", 5000))
    answer = client.get("/health")
    assert answer.json()["version"] == version()
    assert answer.headers["X-CCS-Version"] == version()
