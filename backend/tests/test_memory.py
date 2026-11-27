"""
Tests for Phase 4: SQLite memory upsert/increment, DIGIPIN cell snapping,
changing a later resolve, GeoJSON export, and /api/encode for emergency.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.config import settings
from backend.app.digipin_util import decode_digipin, encode_digipin, format_digipin
from backend.app.geo import haversine
from backend.app.main import app


def test_confirm_increments_and_changes_later_resolve(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", str(tmp_path / "test_mem.db"))
    monkeypatch.setattr(settings, "demo_fixture", "1")

    target_lat, target_lng = 19.0762, 72.8781
    dp = format_digipin(encode_digipin(target_lat, target_lng))

    with TestClient(app) as client:
        # 1. Before teaching/confirming, "Kallu Panwari ke paas" is not in fixture
        r_before = client.post("/api/resolve", json={
            "transcript": "Kallu Panwari ke paas",
            "lang": "hi",
            "gps": {"lat": 19.0760, "lng": 72.8777, "acc": 15.0},
            "whisper": False,
        })
        assert r_before.status_code == 200
        assert r_before.json()["status"] == "teach"

        # 2. First confirm creates alias with confirmations=1
        r_c1 = client.post("/api/confirm", json={
            "pin": {"lat": target_lat, "lng": target_lng},
            "digipin": dp,
            "aliases": [{"text": "Kallu Panwari", "lang": "hi"}],
        })
        assert r_c1.status_code == 200 and r_c1.json()["saved"] == 1

        # 3. Second confirm + arrived increments confirmations to 3
        client.post("/api/confirm", json={
            "pin": {"lat": target_lat, "lng": target_lng},
            "digipin": dp,
            "aliases": [{"text": "Kallu Panwari", "lang": "hi"}],
        })
        r_arr = client.post("/api/arrived", json={
            "digipin": dp,
            "lat": target_lat,
            "lng": target_lng,
            "aliases": [{"text": "Kallu Panwari", "lang": "hi"}],
        })
        assert r_arr.status_code == 200

        # 4. Verify confirmations == 3 and coordinates snapped to DIGIPIN cell center
        mem = client.get("/api/memory").json()
        assert mem["count"] == 1
        alias = mem["aliases"][0]
        assert alias["confirmations"] == 3
        snapped_lat, snapped_lng = decode_digipin(dp)
        assert haversine(alias["lat"], alias["lng"], snapped_lat, snapped_lng) < 0.1

        # 5. Later resolve now finds "Kallu Panwari" via memory!
        r_after = client.post("/api/resolve", json={
            "transcript": "Kallu Panwari ke paas",
            "lang": "hi",
            "gps": {"lat": 19.0760, "lng": 72.8777, "acc": 15.0},
            "whisper": False,
        })
        assert r_after.status_code == 200
        data_after = r_after.json()
        assert data_after["status"] == "ok"
        assert any(c["source"] == "memory" for c in data_after["candidates"])

        # 6. GeoJSON export returns valid FeatureCollection
        geo = client.get("/api/memory.geojson")
        assert geo.status_code == 200
        assert "application/geo+json" in geo.headers["content-type"]
        gj = geo.json()
        assert gj["type"] == "FeatureCollection"
        assert len(gj["features"]) == 1
        assert gj["features"][0]["properties"]["confirmations"] == 3


def test_encode_endpoint_for_emergency():
    with TestClient(app) as client:
        resp = client.get("/api/encode?lat=19.0760&lng=72.8777")
        assert resp.status_code == 200
        data = resp.json()
        assert "-" in data["digipin"]
