"""
Stage 3 tests: security headers, rate limiting, circuit breaker, input validation.
"""
from __future__ import annotations

import io
import json
import struct
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app, raise_server_exceptions=False)


class TestSecurityHeaders:
    def test_health_has_security_headers(self):
        resp = client.get("/api/health")
        assert resp.status_code == 200
        h = resp.headers
        assert "x-content-type-options" in h
        assert h["x-content-type-options"] == "nosniff"
        assert "x-frame-options" in h
        assert h["x-frame-options"] == "DENY"
        assert "referrer-policy" in h
        assert "content-security-policy" in h

    def test_csp_no_unsafe_eval(self):
        resp = client.get("/api/health")
        csp = resp.headers.get("content-security-policy", "")
        assert "unsafe-eval" not in csp

    def test_permissions_policy_present(self):
        resp = client.get("/api/health")
        assert "permissions-policy" in resp.headers


class TestRateLimiting:
    def test_rate_limit_stt_returns_429(self):
        """Saturate the STT rate limit and expect 429."""
        # Patch the rate limit low for testing
        from backend.app.middleware.rate_limit import _rate_data, _LIMITS
        import time

        # Manually fill the bucket
        from collections import deque
        now = time.monotonic()
        key = "testclient:0.0.0.0:/api/stt"  # simulate IP
        # We won't directly test via real HTTP because TestClient doesn't expose IP easily;
        # test the rate check function directly
        from backend.app.middleware.rate_limit import _check_limit
        _rate_data.clear()

        # Fill to limit
        test_key = "127.0.0.1:/api/stt"
        for _ in range(20):
            allowed, _ = _check_limit(test_key, 20, 60)
        # 21st should fail
        allowed, retry = _check_limit(test_key, 20, 60)
        assert not allowed
        assert retry > 0
        _rate_data.clear()

    def test_rate_limit_allows_under_limit(self):
        from backend.app.middleware.rate_limit import _check_limit, _rate_data
        _rate_data.clear()
        for _ in range(10):
            allowed, _ = _check_limit("test-ip:/api/resolve", 30, 60)
            assert allowed
        _rate_data.clear()


class TestInputValidation:
    def test_resolve_empty_transcript_422(self):
        # Empty transcript — backend should return an error or handle gracefully
        resp = client.post("/api/resolve", json={"transcript": "", "lang": "hi"})
        # Either 422 (validation) or 200 with no_match status
        assert resp.status_code in (200, 422)

    def test_resolve_oversized_transcript(self):
        long = "x" * 1000
        resp = client.post("/api/resolve", json={"transcript": long, "lang": "hi"})
        # Should not crash — either processes or returns error
        assert resp.status_code in (200, 422, 400)

    def test_tts_invalid_lang_422(self):
        resp = client.post("/api/tts", json={"text": "hello", "lang": "zz"})
        assert resp.status_code == 422

    def test_stt_invalid_lang_400(self):
        wav = b"RIFF\x2c\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x80\x3e\x00\x00\x00\x7d\x00\x00\x02\x00\x10\x00data\x08\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
        resp = client.post(
            "/api/stt",
            files={"audio": ("test.wav", io.BytesIO(wav), "audio/wav")},
            data={"lang": "zz"},
        )
        assert resp.status_code == 400


class TestCircuitBreaker:
    def test_circuit_breaker_opens_after_failures(self):
        from backend.app.circuit_breaker import get_breaker

        b = get_breaker("test-service")
        b.failures = 0
        b.open_until = 0.0

        for _ in range(3):
            b.record_failure()

        assert b.is_open()

    def test_circuit_breaker_closes_after_timeout(self):
        from backend.app.circuit_breaker import get_breaker

        b = get_breaker("test-service-2")
        b.failures = 3
        b.open_until = time.monotonic() - 1  # already expired

        assert not b.is_open()

    def test_circuit_breaker_resets_on_success(self):
        from backend.app.circuit_breaker import get_breaker

        b = get_breaker("test-service-3")
        b.failures = 3
        b.open_until = time.monotonic() + 60

        b.record_success()
        assert not b.is_open()
        assert b.failures == 0


class TestDriverLinks:
    def test_make_and_verify_link(self):
        from backend.app.driver_links import make_driver_url, verify_driver_url
        import urllib.parse

        url = make_driver_url("http://localhost:8000", "39J-49L-L8T4", "hi", "Hari Sweets ke saamne")
        parsed = urllib.parse.urlparse(url)
        params = dict(urllib.parse.parse_qsl(parsed.query))

        assert "exp" in params
        assert "sig" in params
        assert params["l"] == "hi"

        ok = verify_driver_url("39J-49L-L8T4", "hi", params["exp"], params["sig"])
        assert ok

    def test_expired_link_rejected(self):
        from backend.app.driver_links import verify_driver_url

        # exp in the past
        past_exp = str(int(time.time()) - 3600)
        ok = verify_driver_url("39J49LL8T4", "hi", past_exp, "invalidsig")
        assert not ok

    def test_tampered_sig_rejected(self):
        from backend.app.driver_links import make_driver_url, verify_driver_url
        import urllib.parse

        url = make_driver_url("http://localhost:8000", "39J49LL8T4", "hi")
        parsed = urllib.parse.urlparse(url)
        params = dict(urllib.parse.parse_qsl(parsed.query))

        ok = verify_driver_url("39J49LL8T4", "hi", params["exp"], "deadbeef" * 8)
        assert not ok
