"""Call Layer endpoints – simulated call state and utterance mediation."""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
import time
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.app import community
from backend.app.call_state import create_call, get_call
from backend.app.config import settings
from backend.app.deadline import Deadline
from backend.app.layer import process_selected_pin, process_utterance
from backend.app.neighborhood import schedule_prefetch

router = APIRouter()
logger = logging.getLogger(__name__)

_SCRIPT_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "call_script.json"


class LatLngPoint(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    acc: float = Field(25.0, ge=0.0, le=50000.0)


class CreateCallRequest(BaseModel):
    customer_lang: Literal["hi", "en", "mr", "ta"] = "hi"
    driver_lang: Literal["hi", "en", "mr", "ta"] = "en"
    gps: Optional[LatLngPoint] = None
    # Unguessable per-device id (a telephony bridge would derive it from caller ID).
    caller_token: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{16,128}$")


class UtteranceRequest(BaseModel):
    speaker: Literal["customer", "driver"]
    text: str = Field(..., min_length=1, max_length=500)
    lang: Literal["hi", "en", "mr", "ta"] = "hi"
    gps: Optional[LatLngPoint] = None
    selected_pin: Optional[LatLngPoint] = None
    selected_name: Optional[str] = Field(None, max_length=120)
    selected_source: Optional[Literal["drag", "option"]] = None
    driver_pos: Optional[LatLngPoint] = None
    use_fixture: Optional[bool] = None
    area_hint: Optional[str] = Field(None, max_length=80)
    heading_deg: Optional[float] = Field(None, ge=0.0, lt=360.0)


@router.post("/call")
async def start_call(req: CreateCallRequest) -> dict:
    if req.gps and not (2.5 <= req.gps.lat <= 38.5 and 63.5 <= req.gps.lng <= 99.5):
        raise HTTPException(status_code=400, detail="Location outside India bounds")
    state = create_call(customer_lang=req.customer_lang, driver_lang=req.driver_lang)
    warming = False
    state.caller_hash = community.caller_hash(req.caller_token)
    try:
        state.home_pin = await community.get_home(state.caller_hash)
    except Exception as exc:
        logger.warning("Home pin lookup failed (%s)", type(exc).__name__)
    if req.gps and req.gps.acc <= 1000:
        state.customer_gps = req.gps.model_dump()
        # Warm the neighbourhood gazetteer while the driver is still asking.
        warming = schedule_prefetch(state.call_id, req.gps.lat, req.gps.lng)
    return {
        "call_id": state.call_id,
        "customer_lang": state.customer_lang,
        "driver_lang": state.driver_lang,
        "warming": warming,
        "home_saved": state.home_pin is not None,
    }


@router.get("/call/{call_id}/events")
async def call_events(call_id: str, request: Request) -> StreamingResponse:
    """Server-sent events: the driver map updates as soon as the pin or route changes."""
    state = get_call(call_id)
    if not state:
        raise HTTPException(status_code=404, detail="Call not found or expired")
    if len(state.subscribers) >= _MAX_SUBSCRIBERS_PER_CALL:
        raise HTTPException(status_code=429, detail="Too many listeners for this call")
    queue: asyncio.Queue = asyncio.Queue(maxsize=16)
    state.subscribers.add(queue)

    async def stream():
        try:
            yield "retry: 2000\n\n"
            yield _sse({"kind": "snapshot", "state": state.to_dict()})
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    if state.is_expired():
                        break
                    yield ": heartbeat\n\n"
                    continue
                yield _sse(payload)
        finally:
            state.subscribers.discard(queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


_MAX_SUBSCRIBERS_PER_CALL = 4


def _sse(payload: dict) -> str:
    return f"event: state\ndata: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"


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
                    selected_source=req.selected_source,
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
                area_hint=req.area_hint,
                heading_deg=req.heading_deg,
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


@router.get("/call/{call_id}/landmarks")
async def call_landmarks(call_id: str) -> dict:
    """Community landmarks near the customer that this caller may see. Never home pins."""
    state = get_call(call_id)
    if not state:
        raise HTTPException(status_code=404, detail="Call not found or expired")
    fix = state.customer_gps
    if not fix:
        return {"landmarks": []}
    rows = await community.nearby(fix["lat"], fix["lng"], 300, state.caller_hash or community.anonymous_hash(call_id))
    return {"landmarks": [
        {
            "id": r["id"], "name": r["name_raw"], "lat": r["lat"], "lng": r["lng"],
            "sigma_m": r["sigma_m"], "status": r["status"], "confirmations": r["n_obs"],
        }
        for r in rows
    ]}


@router.get("/call-script")
async def get_call_script() -> dict:
    if _SCRIPT_PATH.exists():
        return json.loads(_SCRIPT_PATH.read_text(encoding="utf-8"))
    return {"scenes": []}
