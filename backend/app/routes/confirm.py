"""Confirm endpoint – user confirmed the pin; store aliases."""
from __future__ import annotations

from typing import List, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.app.memory import upsert_alias

router = APIRouter()


class PinPoint(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)


class AliasInput(BaseModel):
    text: str = Field(..., min_length=1, max_length=200)
    lang: Literal["hi", "en", "mr", "ta"] = "hi"


class ConfirmRequest(BaseModel):
    pin: PinPoint
    digipin: str = Field(..., min_length=8, max_length=16)
    aliases: List[AliasInput] = Field(default_factory=list, max_length=20)


@router.post("/confirm")
async def confirm(req: ConfirmRequest) -> dict:
    if not (2.5 <= req.pin.lat <= 38.5 and 63.5 <= req.pin.lng <= 99.5):
        raise HTTPException(status_code=400, detail="Location outside India bounds")
    for alias in req.aliases:
        await upsert_alias(
            alias_raw=alias.text,
            lang=alias.lang,
            digipin=req.digipin,
            lat=req.pin.lat,
            lng=req.pin.lng,
        )
    return {"ok": True, "saved": len(req.aliases)}
