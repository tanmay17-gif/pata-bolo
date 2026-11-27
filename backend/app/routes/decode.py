"""Encode & decode DIGIPIN endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.digipin_util import decode_digipin, encode_digipin, format_digipin

router = APIRouter()


@router.get("/decode")
async def decode(digipin: str) -> dict:
    try:
        lat, lng = decode_digipin(digipin)
        return {"lat": lat, "lng": lng}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/encode")
async def encode(lat: float, lng: float) -> dict:
    try:
        code = format_digipin(encode_digipin(lat, lng))
        return {"digipin": code, "lat": lat, "lng": lng}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
