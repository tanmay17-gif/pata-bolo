"""Decode DIGIPIN → lat/lng."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.digipin_util import decode_digipin

router = APIRouter()


@router.get("/decode")
async def decode(digipin: str) -> dict:
    try:
        lat, lng = decode_digipin(digipin)
        return {"lat": lat, "lng": lng}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
