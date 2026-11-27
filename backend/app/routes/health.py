"""Health and config endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from backend.app.config import settings

router = APIRouter()


@router.get("/health")
async def health() -> dict:
    return {"ok": True}


@router.get("/config")
async def config() -> dict:
    return {
        "stt": "browser",
        "llm": settings.has_llm,
        "llm_provider": (
            "gemini" if settings.gemini_api_key
            else "openrouter" if settings.openrouter_api_key
            else None
        ),
        "overpass": "fixture" if settings.use_demo_fixture else "live",
        "demo": settings.use_demo_fixture,
    }
