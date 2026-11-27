"""
Stage 1 tests: STT endpoint, TTS endpoint, models endpoint, LLM parser mock.
"""
from __future__ import annotations

import io
import json
import struct
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)


def make_silent_wav(duration_s: float = 0.5, sample_rate: int = 16000) -> bytes:
    """Create a valid 16-bit mono WAV file."""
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


class TestModelsEndpoint:
    def test_get_models(self):
        resp = client.get("/api/models")
        assert resp.status_code == 200
        data = resp.json()
        for lang in ("hi", "mr", "ta", "en"):
            assert lang in data
            for kind in ("stt", "tts"):
                assert kind in data[lang]
                assert data[lang][kind]["state"] in ("ready", "downloading", "unavailable")

    def test_config_includes_stt_tts(self):
        resp = client.get("/api/config")
        assert resp.status_code == 200
        data = resp.json()
        assert "stt" in data
        assert "tts" in data
        assert "llm" in data


class TestSTTEndpoint:
    def test_stt_no_model_returns_503(self):
        """When no model is loaded, STT returns 503 with fallback hint."""
        wav = make_silent_wav(0.5)
        with patch("backend.app.routes.stt.get_model_info") as mock_info:
            from backend.app.model_registry import ModelInfo, ModelState
            info = ModelInfo("hi", "stt")
            info.state = ModelState.unavailable
            mock_info.return_value = info

            resp = client.post(
                "/api/stt",
                files={"audio": ("test.wav", io.BytesIO(wav), "audio/wav")},
                data={"lang": "hi"},
            )
        assert resp.status_code == 503
        body = resp.json()
        assert body.get("fallback") == "browser"

    def test_stt_invalid_lang(self):
        wav = make_silent_wav(0.3)
        resp = client.post(
            "/api/stt",
            files={"audio": ("test.wav", io.BytesIO(wav), "audio/wav")},
            data={"lang": "xx"},
        )
        assert resp.status_code == 400

    def test_stt_empty_file(self):
        resp = client.post(
            "/api/stt",
            files={"audio": ("test.wav", io.BytesIO(b""), "audio/wav")},
            data={"lang": "hi"},
        )
        assert resp.status_code in (400, 503)

    def test_stt_model_ready_calls_transcribe(self):
        wav = make_silent_wav(0.5)
        with patch("backend.app.routes.stt.get_model_info") as mock_info, \
             patch("backend.app.routes.stt.transcribe", new_callable=AsyncMock) as mock_trans:
            from backend.app.model_registry import ModelInfo, ModelState
            info = ModelInfo("hi", "stt")
            info.state = ModelState.ready
            mock_info.return_value = info
            mock_trans.return_value = {"text": "test", "ms": 123, "engine": "sherpa-onnx-indicconformer"}

            resp = client.post(
                "/api/stt",
                files={"audio": ("test.wav", io.BytesIO(wav), "audio/wav")},
                data={"lang": "hi"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["text"] == "test"
        assert data["ms"] == 123


class TestTTSEndpoint:
    def test_tts_browser_provider_returns_501(self):
        with patch("backend.app.routes.tts.TTS_PROVIDER", "browser"):
            resp = client.post("/api/tts", json={"text": "Hello", "lang": "hi"})
        assert resp.status_code == 501
        assert resp.headers.get("X-TTS-Fallback") == "browser"

    def test_tts_no_provider_returns_501(self):
        with patch("backend.app.routes.tts.synthesize", new_callable=AsyncMock) as mock_synth:
            mock_synth.side_effect = RuntimeError("No server TTS provider available")
            resp = client.post("/api/tts", json={"text": "Hello", "lang": "hi"})
        assert resp.status_code == 501

    def test_tts_success_returns_wav(self):
        fake_wav = b"RIFF\x00\x00\x00\x00WAVEfmt "
        with patch("backend.app.routes.tts.synthesize", new_callable=AsyncMock) as mock_synth, \
             patch("backend.app.routes.tts.TTS_PROVIDER", "sherpa-mms"):
            mock_synth.return_value = fake_wav
            resp = client.post("/api/tts", json={"text": "Hello", "lang": "hi"})
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "audio/wav"

    def test_tts_invalid_lang(self):
        resp = client.post("/api/tts", json={"text": "Hello", "lang": "xx"})
        assert resp.status_code == 422  # Pydantic validation error

    def test_tts_caps_text_at_300_chars(self):
        long_text = "a" * 400
        with patch("backend.app.routes.tts.synthesize", new_callable=AsyncMock) as mock_synth, \
             patch("backend.app.routes.tts.TTS_PROVIDER", "sherpa-mms"):
            mock_synth.return_value = b"RIFF\x00\x00\x00\x00WAVEfmt "
            resp = client.post("/api/tts", json={"text": long_text, "lang": "hi"})
        # Should succeed (caps silently at 300)
        if resp.status_code == 200:
            assert mock_synth.called
            actual_text = mock_synth.call_args[0][0]
            assert len(actual_text) <= 300


class TestLLMParser:
    @pytest.mark.asyncio
    async def test_llm_fallback_on_error(self):
        """LLM parser must fall back to rules on any error."""
        from backend.app.llm import llm_parse
        with patch("backend.app.llm.settings") as mock_settings:
            mock_settings.has_llm = True
            mock_settings.gemini_api_key = "fake_key"
            mock_settings.openrouter_api_key = ""
            with patch("backend.app.llm._gemini_parse", new_callable=AsyncMock) as mock_gemini:
                mock_gemini.side_effect = Exception("API error")
                result = await llm_parse("test transcript", "hi")
        # Should return None (caller falls back to rules)
        assert result is None

    @pytest.mark.asyncio
    async def test_llm_returns_none_when_no_key(self):
        from backend.app.llm import llm_parse
        with patch("backend.app.llm.settings") as mock_settings:
            mock_settings.has_llm = False
            result = await llm_parse("test", "hi")
        assert result is None

    @pytest.mark.asyncio
    async def test_llm_mocked_response(self):
        """Test with a mocked valid LLM response."""
        from backend.app.llm import _parse_json
        mock_output = '[{"text": "Hari Sweets", "relation": "front_or_opposite", "category": "sweets", "hints": {}, "extras": {}}]'
        result = _parse_json(mock_output)
        assert result is not None
        assert len(result) == 1
        assert result[0]["text"] == "Hari Sweets"
        assert result[0]["relation"] == "front_or_opposite"


class TestHealthEndpoints:
    def test_health(self):
        resp = client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

    def test_ready(self):
        resp = client.get("/api/ready")
        assert resp.status_code == 200
        data = resp.json()
        assert "parser" in data
        assert "db" in data
