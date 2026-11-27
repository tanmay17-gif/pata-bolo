"""
API smoke tests: /api/health and /api/config with no env vars.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_config_no_keys(client):
    resp = client.get("/api/config")
    assert resp.status_code == 200
    data = resp.json()
    assert "stt" in data
    assert data["stt"] in ("server", "browser")
    assert "llm" in data
    assert "overpass" in data
