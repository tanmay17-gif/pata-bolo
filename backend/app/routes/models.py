"""Models status endpoint – GET /api/models."""
from __future__ import annotations

from fastapi import APIRouter
from backend.app.model_registry import all_model_states

router = APIRouter()


@router.get("/models")
async def models_status() -> dict:
    """Return per-language, per-kind model state: ready | downloading | unavailable."""
    return all_model_states()
