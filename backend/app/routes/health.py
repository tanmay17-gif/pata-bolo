"""Health, config, and ready endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from backend.app.config import settings

router = APIRouter()


@router.get("/health")
async def health() -> dict:
    """Liveness check."""
    return {"ok": True}


@router.get("/ready")
async def ready() -> dict:
    """Readiness check: DB reachable + parser loaded. Model state informational."""
    checks: dict = {"parser": True}

    # DB check
    try:
        import aiosqlite
        async with aiosqlite.connect(settings.db_path) as db:
            await db.execute("SELECT 1")
        checks["db"] = True
    except Exception as exc:
        checks["db"] = False
        checks["db_error"] = str(exc)

    # Model states (informational, never fail readiness)
    try:
        from backend.app.model_registry import all_model_states
        checks["models"] = all_model_states()
    except Exception:
        checks["models"] = {}

    checks["ok"] = checks.get("db", False)
    return checks


@router.get("/config")
async def config() -> dict:
    """Return feature flags visible to the frontend."""
    stt_state = "browser"
    try:
        from backend.app.model_registry import is_stt_ready
        from backend.app.stt_engine import STT_PROVIDER
        if STT_PROVIDER in ("auto", "server") and is_stt_ready("hi"):
            stt_state = "server"
    except Exception:
        pass

    tts_state = "browser"
    try:
        from backend.app.tts_engine import TTS_PROVIDER
        from backend.app.model_registry import is_tts_ready
        if TTS_PROVIDER in ("auto", "sherpa-mms") and is_tts_ready("hi"):
            tts_state = "sherpa-mms"
        elif TTS_PROVIDER == "http" and settings.tts_http_url:
            tts_state = "http"
    except Exception:
        pass

    return {
        "stt": stt_state,
        "tts": tts_state,
        "llm": settings.has_llm,
        "llm_provider": (
            "gemini" if settings.gemini_api_key
            else "openrouter" if settings.openrouter_api_key
            else None
        ),
        "overpass": "fixture" if settings.use_demo_fixture else "live",
        "demo": settings.use_demo_fixture,
        "lite": settings.is_lite_mode,
    }
