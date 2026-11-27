"""Resolve endpoint – spoken landmark phrase → pin + DIGIPIN."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend.app.config import settings
from backend.app.llm import llm_parse
from backend.app.overpass import fetch_candidates
from backend.app.parser import parse_transcript
from backend.app.resolver import resolve_location

router = APIRouter()


def _is_in_india(lat: float, lng: float) -> bool:
    return 2.5 <= lat <= 38.5 and 63.5 <= lng <= 99.5


class GPS(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    acc: float = Field(50.0, ge=0.0, le=50000.0)


class ResolveRequest(BaseModel):
    transcript: str = Field(..., max_length=500)
    lang: Literal["hi", "en", "mr", "ta"] = "hi"
    gps: Optional[GPS] = None
    whisper: bool = False
    area_hint: Optional[str] = Field(None, max_length=120)
    use_fixture: Optional[bool] = None

    @field_validator("transcript")
    @classmethod
    def check_transcript(cls, v: str) -> str:
        return v.strip()


@router.post("/prefetch")
async def prefetch_pois(gps: GPS) -> dict:
    """Warm the Overpass cell cache as soon as GPS locks so voice resolution is instant."""
    if not _is_in_india(gps.lat, gps.lng):
        return {"status": "outside_india", "count": 0}
    radius = 1500 if gps.acc > 100 else 1000
    elements, source = await fetch_candidates(gps.lat, gps.lng, radius, use_fixture=settings.use_demo_fixture)
    return {"status": source, "count": len(elements), "radius_m": radius}


@router.post("/resolve")
async def resolve(req: ResolveRequest) -> dict:
    if req.gps and not _is_in_india(req.gps.lat, req.gps.lng):
        raise HTTPException(
            status_code=400,
            detail="Location appears to be outside India. Pata Bolo works within India (2.5–38.5 N, 63.5–99.5 E).",
        )

    use_fixture = settings.use_demo_fixture if req.use_fixture is None else req.use_fixture
    gps_dict = req.gps.model_dump() if req.gps else None

    # Always run rule parser first
    parsed = parse_transcript(req.transcript, req.lang)

    result = await resolve_location(
        parsed=parsed,
        gps=gps_dict,
        lang=req.lang,
        whisper=req.whisper,
        area_hint=req.area_hint,
        use_fixture=use_fixture,
    )

    # Call optional LLM ONLY when rules found 0 landmarks or confidence < 0.6
    if settings.has_llm and (len(parsed) == 0 or result.get("confidence", 0.0) < 0.6):
        llm_parsed = await llm_parse(req.transcript, req.lang)
        if llm_parsed:
            llm_result = await resolve_location(
                parsed=llm_parsed,
                gps=gps_dict,
                lang=req.lang,
                whisper=req.whisper,
                area_hint=req.area_hint,
                use_fixture=use_fixture,
            )
            if llm_result.get("confidence", 0.0) >= result.get("confidence", 0.0):
                return llm_result

    return result
