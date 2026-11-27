"""STT endpoint – POST /api/stt multipart WAV → {text, ms, engine}."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, UploadFile, Form
from fastapi.responses import JSONResponse

from backend.app.model_registry import is_stt_ready, get_model_info, ModelState
from backend.app.stt_engine import transcribe, STT_PROVIDER

router = APIRouter()
logger = logging.getLogger(__name__)

SUPPORTED_LANGS = {"hi", "mr", "ta", "en"}


@router.post("/stt")
async def stt_endpoint(
    audio: UploadFile,
    lang: str = Form("hi"),
) -> JSONResponse:
    """
    Transcribe WAV audio using server IndicConformer STT.

    Returns 503 when model not ready (frontend falls back to browser STT).
    Returns 400 on invalid input.
    Returns 200 with {text, ms, engine} on success.
    """
    # Validate lang
    if lang not in SUPPORTED_LANGS:
        raise HTTPException(status_code=400, detail=f"Unsupported language: {lang}")

    # Check if provider is browser-only
    if STT_PROVIDER == "browser":
        return JSONResponse(
            status_code=503,
            content={"error": "STT_PROVIDER=browser", "fallback": "browser"},
        )

    # Check model readiness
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

    # Read audio data
    wav_data = await audio.read()
    if not wav_data:
        raise HTTPException(status_code=400, detail="Empty audio file")

    try:
        result = await transcribe(lang, wav_data)
        return JSONResponse(content=result)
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
