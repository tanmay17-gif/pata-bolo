"""TTS endpoint – POST /api/tts {text, lang} → audio/wav."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, field_validator

from backend.app.tts_engine import synthesize, TTS_PROVIDER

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

    Returns 501 when no server provider is available → frontend uses speechSynthesis.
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

    try:
        wav_data = await synthesize(req.text, req.lang)
        return Response(
            content=wav_data,
            media_type="audio/wav",
            headers={
                "Cache-Control": "public, max-age=3600",
                "X-TTS-Engine": "sherpa-mms",
            },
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
