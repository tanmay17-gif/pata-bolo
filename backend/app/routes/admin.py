"""Admin metrics endpoint – gated by ADMIN_TOKEN (404 if unset)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Header, HTTPException

from backend.app.circuit_breaker import all_breaker_states
from backend.app.config import settings
from backend.app.metrics import metrics
from backend.app.model_registry import all_model_states

router = APIRouter()


@router.get("/admin/metrics")
async def admin_metrics(authorization: Optional[str] = Header(None)) -> dict:
    token = settings.admin_token.strip()
    if not token:
        raise HTTPException(status_code=404, detail="Not found")
    if authorization != f"Bearer {token}" and authorization != token:
        raise HTTPException(status_code=401, detail="Unauthorized")

    return {
        **metrics.snapshot(),
        "models": all_model_states(),
        "circuit_breakers": all_breaker_states(),
    }
