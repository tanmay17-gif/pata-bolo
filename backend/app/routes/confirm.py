"""Confirm endpoint – user confirmed the pin; store aliases."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from backend.app.memory import upsert_alias

router = APIRouter()


class AliasInput(BaseModel):
    text: str
    lang: str = "hi"


class ConfirmRequest(BaseModel):
    pin: dict  # {lat, lng}
    digipin: str
    aliases: List[AliasInput] = []


@router.post("/confirm")
async def confirm(req: ConfirmRequest) -> dict:
    for alias in req.aliases:
        await upsert_alias(
            alias_raw=alias.text,
            lang=alias.lang,
            digipin=req.digipin,
            lat=req.pin["lat"],
            lng=req.pin["lng"],
        )
    return {"ok": True, "saved": len(req.aliases)}
