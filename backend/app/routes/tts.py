"""TTS endpoint – POST /api/tts {text, lang} → audio/wav."""
from __future__ import annotations

import logging
import time

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, field_validator

from backend.app.concurrency import QueueTimeoutError, acquire_with_timeout, tts_semaphore
from backend.app.metrics import metrics
from backend.app.tts_engine import TTS_PROVIDER, get_cached_tts, synthesize

router = APIRouter()
logger = logging.getLogger(__name__)

SUPPORTED_LANGS = {"hi", "mr", "ta", "en"}


class TTSRequest(BaseModel):
    text: str
    lang: str = "hi"

    @field_validator("text")
    @classmethod
    def cap_text(cls, v: str) -> str:
        return v[:300]

    @field_validator("lang")
    @classmethod
    def validate_lang(cls, v: str) -> str:
        if v not in SUPPORTED_LANGS:
            raise ValueError(f"Unsupported language: {v}")
        return v


@router.post("/tts")
async def tts_endpoint(req: TTSRequest) -> Response:
    """
    Synthesize speech for the given text in the requested language.

    Cache hits bypass the concurrency semaphore.
    Returns 501 when no server provider is available → frontend uses speechSynthesis.
    Returns 503 with Retry-After when saturated.
    Returns audio/wav on success.
    """
    if TTS_PROVIDER == "browser":
        return Response(
            status_code=501,
            content=b"",
            media_type="text/plain",
            headers={"X-TTS-Fallback": "browser"},
        )

    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Empty text")

    # Cache hits bypass semaphore
    cached = get_cached_tts(req.text, req.lang)
    if cached is not None:
        metrics.record_cache("tts", True)
        return Response(
            content=cached,
            media_type="audio/wav",
            headers={
                "Cache-Control": "public, max-age=3600",
                "X-TTS-Engine": "sherpa-mms",
                "X-TTS-Cache": "hit",
                "X-TTS-Ms": "0",
            },
        )

    metrics.record_cache("tts", False)
    t0 = time.perf_counter()
    try:
        async with acquire_with_timeout(tts_semaphore, timeout_s=3.0):
            wav_data = await synthesize(req.text, req.lang)
        ms = round((time.perf_counter() - t0) * 1000)
        metrics.record_tts_latency(float(ms))
        return Response(
            content=wav_data,
            media_type="audio/wav",
            headers={
                "Cache-Control": "public, max-age=3600",
                "X-TTS-Engine": "sherpa-mms",
                "X-TTS-Cache": "miss",
                "X-TTS-Ms": str(ms),
            },
        )
    except QueueTimeoutError:
        return Response(
            status_code=503,
            content=b"",
            media_type="text/plain",
            headers={"Retry-After": "3", "X-TTS-Fallback": "browser"},
        )
    except RuntimeError as exc:
        logger.info("TTS unavailable: %s", exc)
        return Response(
            status_code=501,
            content=b"",
            media_type="text/plain",
            headers={"X-TTS-Fallback": "browser", "X-TTS-Error": str(exc)[:100]},
        )
    except Exception as exc:
        logger.error("TTS error: %s", exc)
        raise HTTPException(status_code=500, detail="TTS synthesis failed")
