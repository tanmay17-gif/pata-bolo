"""Arrived endpoint – driver confirmed arrival; feed memory."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from backend.app.memory import upsert_alias

router = APIRouter()


class AliasInput(BaseModel):
    text: str
    lang: str = "hi"


class ArrivedRequest(BaseModel):
    digipin: str
    lat: float
    lng: float
    aliases: Optional[List[AliasInput]] = None


@router.post("/arrived")
async def arrived(req: ArrivedRequest) -> dict:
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
