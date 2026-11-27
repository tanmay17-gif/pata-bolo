"""STT endpoint – POST /api/stt multipart WAV → {text, ms, engine}."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from backend.app.concurrency import QueueTimeoutError, acquire_with_timeout, stt_semaphore
from backend.app.metrics import metrics
from backend.app.model_registry import ModelState, get_model_info
from backend.app.stt_engine import STT_PROVIDER, transcribe

router = APIRouter()
logger = logging.getLogger(__name__)

SUPPORTED_LANGS = {"hi", "mr", "ta", "en"}
MAX_WAV_BYTES = 1 * 1024 * 1024  # 1 MB


@router.post("/stt")
async def stt_endpoint(
    audio: UploadFile,
    lang: str = Form("hi"),
) -> JSONResponse:
    """
    Transcribe WAV audio using server IndicConformer STT.

    Returns 503 with Retry-After when saturated or model not ready (frontend falls back to browser STT).
    Returns 400 on invalid input.
    Returns 200 with {text, ms, engine} on success.
    """
    if lang not in SUPPORTED_LANGS:
        raise HTTPException(status_code=400, detail=f"Unsupported language: {lang}")

    if STT_PROVIDER == "browser":
        return JSONResponse(
            status_code=503,
            content={"error": "STT_PROVIDER=browser", "fallback": "browser"},
        )

    info = get_model_info(lang, "stt")
    if info.state != ModelState.ready:
        return JSONResponse(
            status_code=503,
            content={
                "error": f"STT model for {lang} is {info.state.value}",
                "fallback": "browser",
                "state": info.state.value,
            },
        )

    wav_data = await audio.read(MAX_WAV_BYTES + 1)
    if not wav_data:
        raise HTTPException(status_code=400, detail="Empty audio file")
    if len(wav_data) > MAX_WAV_BYTES:
        raise HTTPException(status_code=413, detail="WAV file exceeds 1 MB limit")

    try:
        async with acquire_with_timeout(stt_semaphore, timeout_s=3.0):
            result = await transcribe(lang, wav_data)
            if "ms" in result:
                metrics.record_stt_latency(float(result["ms"]))
            return JSONResponse(content=result)
    except QueueTimeoutError:
        return JSONResponse(
            status_code=503,
            content={"error": "Speech engine busy", "fallback": "browser"},
            headers={"Retry-After": "3"},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        logger.warning("STT runtime error: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"error": str(exc), "fallback": "browser"},
        )
    except Exception as exc:
        logger.error("STT unexpected error: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"error": "Internal STT error", "fallback": "browser"},
        )
