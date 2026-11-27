"""Resolve endpoint – spoken landmark phrase → pin + DIGIPIN."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

from backend.app.config import settings
from backend.app.llm import llm_parse
from backend.app.parser import parse_transcript
from backend.app.resolver import resolve_location

router = APIRouter()


class GPS(BaseModel):
    lat: float
    lng: float
    acc: float = 50.0


class ResolveRequest(BaseModel):
    transcript: str
    lang: str = "hi"
    gps: Optional[GPS] = None
    whisper: bool = False
    area_hint: Optional[str] = None
    use_fixture: Optional[bool] = None


@router.post("/resolve")
async def resolve(req: ResolveRequest) -> dict:
    parsed = None
    if settings.has_llm:
        parsed = await llm_parse(req.transcript, req.lang)
    if not parsed:
        parsed = parse_transcript(req.transcript, req.lang)

    use_fixture = settings.use_demo_fixture if req.use_fixture is None else req.use_fixture

    result = await resolve_location(
        parsed=parsed,
        gps=req.gps.model_dump() if req.gps else None,
        lang=req.lang,
        whisper=req.whisper,
        area_hint=req.area_hint,
        use_fixture=use_fixture,
    )
    return result
