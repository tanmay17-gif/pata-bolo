"""Arrived endpoint – driver confirmed arrival; feed memory."""
from __future__ import annotations

from typing import List, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.app.memory import upsert_alias

router = APIRouter()


class AliasInput(BaseModel):
    text: str = Field(..., min_length=1, max_length=200)
    lang: Literal["hi", "en", "mr", "ta"] = "hi"


class ArrivedRequest(BaseModel):
    digipin: str = Field(..., min_length=8, max_length=16)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    aliases: Optional[List[AliasInput]] = Field(None, max_length=20)


@router.post("/arrived")
async def arrived(req: ArrivedRequest) -> dict:
    if not (2.5 <= req.lat <= 38.5 and 63.5 <= req.lng <= 99.5):
        raise HTTPException(status_code=400, detail="Location outside India bounds")
    count = 0
    if req.aliases:
        for alias in req.aliases:
            await upsert_alias(
                alias_raw=alias.text,
                lang=alias.lang,
                digipin=req.digipin,
                lat=req.lat,
                lng=req.lng,
            )
            count += 1
    return {"ok": True, "saved": count}
