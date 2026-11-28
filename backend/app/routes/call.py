"""Call Layer endpoints – simulated call state and utterance mediation."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import time
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.app.call_state import create_call, get_call
from backend.app.config import settings
from backend.app.deadline import Deadline
from backend.app.layer import process_selected_pin, process_utterance
from backend.app.neighborhood import schedule_prefetch

router = APIRouter()

_SCRIPT_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "call_script.json"


class LatLngPoint(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    acc: float = Field(25.0, ge=0.0, le=50000.0)


class CreateCallRequest(BaseModel):
    customer_lang: Literal["hi", "en", "mr", "ta"] = "hi"
    driver_lang: Literal["hi", "en", "mr", "ta"] = "ta"
    gps: Optional[LatLngPoint] = None


class UtteranceRequest(BaseModel):
    speaker: Literal["customer", "driver"]
    text: str = Field(..., min_length=1, max_length=500)
    lang: Literal["hi", "en", "mr", "ta"] = "hi"
    gps: Optional[LatLngPoint] = None
    selected_pin: Optional[LatLngPoint] = None
    selected_name: Optional[str] = Field(None, max_length=120)
    driver_pos: Optional[LatLngPoint] = None
    use_fixture: Optional[bool] = None


@router.post("/call")
async def start_call(req: CreateCallRequest) -> dict:
    if req.gps and not (2.5 <= req.gps.lat <= 38.5 and 63.5 <= req.gps.lng <= 99.5):
        raise HTTPException(status_code=400, detail="Location outside India bounds")
    state = create_call(customer_lang=req.customer_lang, driver_lang=req.driver_lang)
    if req.gps:
        schedule_prefetch(state.call_id, req.gps.lat, req.gps.lng)
    return {
        "call_id": state.call_id,
        "customer_lang": state.customer_lang,
        "driver_lang": state.driver_lang,
    }


@router.get("/call/{call_id}")
async def read_call(call_id: str) -> dict:
    state = get_call(call_id)
    if not state:
        raise HTTPException(status_code=404, detail="Call not found or expired")
    return state.to_dict()


@router.post("/call/{call_id}/utterance")
async def call_utterance(call_id: str, req: UtteranceRequest) -> dict:
    state = get_call(call_id)
    if not state:
        raise HTTPException(status_code=404, detail="Call not found or expired")

    if req.gps and not (2.5 <= req.gps.lat <= 38.5 and 63.5 <= req.gps.lng <= 99.5):
        raise HTTPException(status_code=400, detail="Location outside India bounds")
    if req.selected_pin and not (
        2.5 <= req.selected_pin.lat <= 38.5 and 63.5 <= req.selected_pin.lng <= 99.5
    ):
        raise HTTPException(status_code=400, detail="Location outside India bounds")
    if req.gps and req.use_fixture is not True:
        schedule_prefetch(call_id, req.gps.lat, req.gps.lng)

    deadline = Deadline.after(8.0)
    started = time.perf_counter()
    try:
        if req.selected_pin:
            return await asyncio.wait_for(
                process_selected_pin(
                    state=state,
                    point=req.selected_pin.model_dump(),
                    place_name=req.selected_name,
                    use_fixture=settings.use_demo_fixture if req.use_fixture is None else req.use_fixture,
                    deadline=deadline,
                ),
                timeout=8.7,
            )
        return await asyncio.wait_for(
            process_utterance(
                state=state,
                speaker=req.speaker,
                text=req.text,
                lang=req.lang,
                gps=req.gps.model_dump() if req.gps else None,
                driver_pos=req.driver_pos.model_dump() if req.driver_pos else None,
                use_fixture=req.use_fixture,
                deadline=deadline,
            ),
            timeout=8.7,
        )
    except asyncio.TimeoutError:
        state.touch()
        return {
            "call_id": state.call_id,
            "intent": "OTHER",
            "entities": {},
            "status": "slow_source",
            "pin": state.pin,
            "digipin": state.digipin,
            "confidence": state.confidence,
            "candidates": [],
            "constraints": [],
            "actions": [],
            "trace": [{
                "step": "deadline",
                "ms": round((time.perf_counter() - started) * 1000, 1),
                "detail": "Utterance stopped at the 8 s resolution budget",
                "data": {"status": "slow_source", "budget_ms": 8000},
            }],
            "using_demo_data": False,
        }


@router.get("/call-script")
async def get_call_script() -> dict:
    if _SCRIPT_PATH.exists():
        return json.loads(_SCRIPT_PATH.read_text(encoding="utf-8"))
    return {"scenes": []}
