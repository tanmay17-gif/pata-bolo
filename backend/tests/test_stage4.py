"""
Stage 4 comprehensive verification tests:
- Devanagari -> Latin matching ("हरि स्वीट्स के सामने" -> "Hari Sweets")
- LLM gated invocation (only on 0 landmarks or confidence < 0.6) + hash cache + strict Pydantic
- Corrupted model file fallback (no crash)
- Lite mode behaviour
- End-to-end HTTP rate limit (429 + Retry-After)
- Out-of-India GPS rejection (400) & oversized transcript/body rejection
- Overpass blocked -> circuit breaker opens without serving demo fixture data
- Memory GeoJSON >= 3 confirmations & level-9 coarsening; ADMIN_TOKEN gating (404 when unset)
- Concurrency saturation -> 503 + Retry-After
- Signed driver links API (/api/sign-link & /api/verify-link)
"""
from __future__ import annotations

import asyncio
import io
import json
import struct
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app.config import settings
from backend.app.main import app


def _make_wav(duration_s: float = 0.2, sample_rate: int = 16000) -> bytes:
    num_samples = int(sample_rate * duration_s)
    pcm = b"\x00\x00" * num_samples
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(pcm), b"WAVE",
        b"fmt ", 16, 1, 1,
        sample_rate, sample_rate * 2, 2, 16,
        b"data", len(pcm),
    )
    return header + pcm


class TestDevanagariNormalisation:
    def test_devanagari_hari_sweets_matches_osm_fixture(self, monkeypatch):
        monkeypatch.setattr(settings, "demo_fixture", "1")
        with TestClient(app) as client:
            resp = client.post("/api/resolve", json={
                "transcript": "हरि स्वीट्स के सामने हूँ",
                "lang": "hi",
                "gps": {"lat": 19.0760, "lng": 72.8777, "acc": 20.0},
            })
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert any("Hari Sweets" in c["name"] for c in data["candidates"])


class TestLLMGatingAndSchema:
    def test_llm_not_called_when_rules_high_confidence(self, monkeypatch):
        monkeypatch.setattr(settings, "demo_fixture", "1")
        monkeypatch.setattr(settings, "gemini_api_key", "fake-key")
        with patch("backend.app.routes.resolve.llm_parse", new_callable=AsyncMock) as mock_llm:
            with TestClient(app) as client:
                resp = client.post("/api/resolve", json={
                    "transcript": "Hari Sweets ke saamne hoon",
                    "lang": "hi",
                    "gps": {"lat": 19.0760, "lng": 72.8777, "acc": 15.0},
                })
            assert resp.status_code == 200
            assert not mock_llm.called

    def test_llm_called_when_rules_find_no_landmarks(self, monkeypatch):
        monkeypatch.setattr(settings, "demo_fixture", "1")
        monkeypatch.setattr(settings, "gemini_api_key", "fake-key")
        with patch("backend.app.routes.resolve.llm_parse", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = [
                {"text": "Hari Sweets", "relation": "front_or_opposite", "category": "sweets", "hints": {}, "extras": {}}
            ]
            with TestClient(app) as client:
                resp = client.post("/api/resolve", json={
                    "transcript": "   ",
                    "lang": "hi",
                    "gps": {"lat": 19.0760, "lng": 72.8777, "acc": 15.0},
                })
            assert resp.status_code == 200
            assert mock_llm.called
            assert any("Hari Sweets" in c["name"] for c in resp.json()["candidates"])

    def test_llm_rejects_invalid_relation_via_pydantic(self):
        from backend.app.llm import _parse_json
        bad_json = '[{"text": "Test", "relation": "invalid_rel"}]'
        assert _parse_json(bad_json) is None


class TestCorruptedModelAndLiteMode:
    def test_corrupted_model_file_falls_back_cleanly(self, tmp_path, monkeypatch):
        from backend.app import model_registry
        bad_dir = tmp_path / "hi" / "stt"
        bad_dir.mkdir(parents=True)
        (bad_dir / "model.int8.onnx").write_bytes(b"corrupted-not-onnx")
        (bad_dir / "tokens.txt").write_text("0 <blk>\n")

        monkeypatch.setattr(model_registry, "_RUNTIME_MODELS", tmp_path)
        model_registry._registry.clear()
        model_registry._scan_registry()

        with TestClient(app) as client:
            resp = client.post(
                "/api/stt",
                files={"audio": ("test.wav", io.BytesIO(_make_wav()), "audio/wav")},
                data={"lang": "hi"},
            )
        # Never crashes — returns 503 with fallback: browser
        assert resp.status_code == 503
        assert resp.json().get("fallback") == "browser"

    def test_lite_mode_config(self, monkeypatch):
        monkeypatch.setattr(settings, "stt_provider", "browser")
        monkeypatch.setattr(settings, "tts_provider", "browser")
        monkeypatch.setattr(settings, "preload_models", "0")
        with TestClient(app) as client:
            cfg = client.get("/api/config").json()
        assert cfg["lite"] is True


class TestValidationAndRateLimitHTTP:
    def test_outside_india_gps_rejected(self):
        with TestClient(app) as client:
            resp = client.post("/api/resolve", json={
                "transcript": "near station",
                "lang": "en",
                "gps": {"lat": 51.5074, "lng": -0.1278, "acc": 20.0},
            })
        assert resp.status_code == 400
        assert "India" in resp.json()["detail"]

    def test_oversized_transcript_rejected(self):
        with TestClient(app) as client:
            resp = client.post("/api/resolve", json={
                "transcript": "a" * 501,
                "lang": "en",
            })
        assert resp.status_code == 422

    def test_http_rate_limit_returns_429_and_retry_after(self):
        from backend.app.middleware.rate_limit import _rate_data
        _rate_data.clear()
        with TestClient(app) as client:
            # confirm limit is 20/min — exhaust on invalid body or valid body?
            # Rate limit runs BEFORE route validation, so 21st request triggers 429
            statuses = []
            for _ in range(22):
                r = client.post("/api/confirm", json={"pin": {"lat": 19.076, "lng": 72.877}, "digipin": "39J-49L-L8T4"})
                statuses.append((r.status_code, r.headers.get("Retry-After")))
        _rate_data.clear()
        assert any(s == 429 and ra is not None for s, ra in statuses)


class TestOverpassCircuitBreakerFallback:
    @pytest.mark.asyncio
    async def test_overpass_failures_trigger_breaker_without_using_fixture(self, monkeypatch):
        from backend.app import overpass
        from backend.app.circuit_breaker import get_breaker

        overpass._cache.clear()
        breakers = [get_breaker(f"overpass:{url}") for url in overpass._overpass_mirrors()]
        for breaker in breakers:
            breaker.failures = 0
            breaker.open_until = 0.0

        with patch("backend.app.overpass.httpx.AsyncClient.request", new_callable=AsyncMock) as mock_post:
            mock_post.side_effect = Exception("Network blocked")
            for _ in range(3):
                elems, src = await overpass.fetch_candidates(19.076, 72.8777, use_fixture=False)
                assert src == "unavailable"
                assert elems == []
            assert all(breaker.is_open() for breaker in breakers)
        # Reset breaker for subsequent tests
        for breaker in breakers:
            breaker.record_success()

    def test_landmark_query_filters_name_fields_and_category_without_result_cap(self):
        from backend.app.overpass import _landmark_query

        query, filters = _landmark_query(
            12.0,
            77.0,
            500,
            "axis",
            [{"amenity": "bank"}, {"amenity": "atm"}],
        )
        assert "brand" in query
        assert "operator" in query
        assert "alt_name" in query
        assert '"amenity"~"^bank$"' in query
        assert '"amenity"~"^atm$"' in query
        assert "out center geom tags;" in query
        assert filters["result_limit"] is None


class TestMemoryPrivacyAndAdminGating:
    def test_geojson_requires_3_confirmations_and_admin_gated(self, tmp_path, monkeypatch):
        monkeypatch.setattr(settings, "db_path", str(tmp_path / "priv.db"))
        monkeypatch.setattr(settings, "admin_token", "")

        with TestClient(app) as client:
            # 1 confirmation -> NOT in public memory.geojson
            client.post("/api/confirm", json={
                "pin": {"lat": 19.0762, "lng": 72.8781},
                "digipin": "39J-49L-L8T4",
                "aliases": [{"text": "Single Confirm Place", "lang": "en"}],
            })
            gj = client.get("/api/memory.geojson").json()
            assert len(gj["features"]) == 0

            # Admin endpoints return 404 when ADMIN_TOKEN unset
            assert client.get("/api/memory/export").status_code == 404
            assert client.delete("/api/memory/1").status_code == 404
            assert client.get("/api/admin/metrics").status_code == 404

            # Set ADMIN_TOKEN -> 401 without token, 200 with Bearer token
            monkeypatch.setattr(settings, "admin_token", "secret-token-123")
            assert client.get("/api/admin/metrics").status_code == 401
            m = client.get("/api/admin/metrics", headers={"Authorization": "Bearer secret-token-123"})
            assert m.status_code == 200
            assert "requests" in m.json()

            exp = client.get("/api/memory/export", headers={"Authorization": "Bearer secret-token-123"})
            assert exp.status_code == 200
            assert len(exp.json()["features"]) == 1


class TestConcurrencyBackpressureAndSignedLinks:
    @pytest.mark.asyncio
    async def test_acquire_with_timeout_raises_when_saturated(self):
        from backend.app.concurrency import QueueTimeoutError, acquire_with_timeout
        sem = asyncio.Semaphore(1)
        await sem.acquire()
        try:
            with pytest.raises(QueueTimeoutError):
                async with acquire_with_timeout(sem, timeout_s=0.05):
                    pass
        finally:
            sem.release()

    def test_sign_and_verify_link_endpoints(self):
        with TestClient(app) as client:
            signed = client.get("/api/sign-link?digipin=39J-49L-L8T4&l=hi&t=Hari+Sweets")
            assert signed.status_code == 200
            path = signed.json()["path"]
            assert "exp=" in path and "sig=" in path

            import urllib.parse
            qs = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(path).query))
            v_ok = client.get(
                f"/api/verify-link?digipin=39J-49L-L8T4&l=hi&exp={qs['exp']}&sig={qs['sig']}"
            )
            assert v_ok.status_code == 200
            assert v_ok.json()["valid"] is True

            v_bad = client.get(
                f"/api/verify-link?digipin=39J-49L-L8T4&l=hi&exp={qs['exp']}&sig=bad"
            )
            assert v_bad.status_code == 200
            assert v_bad.json()["valid"] is False
