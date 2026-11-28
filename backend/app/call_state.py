"""
Pata Bolo – In-memory Call State store with 30-minute TTL.

Holds per-call state: pin, digipin, confidence, customer_phrase, aliases,
last_guidance, driver_pos, and event list.
Never logs transcripts or exact coordinates.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

CALL_TTL_SECONDS = 1800  # 30 minutes


@dataclass
class CallState:
    call_id: str
    customer_lang: str = "hi"
    driver_lang: str = "hi"
    pin: Optional[dict[str, float]] = None
    pin_confirmed: bool = False
    awaiting_customer_location: bool = False
    pending_resolution: Optional[dict[str, Any]] = None
    customer_name: str = "Customer Asha"
    digipin: Optional[str] = None
    confidence: float = 0.0
    customer_phrase: str = ""
    aliases: list[dict[str, str]] = field(default_factory=list)
    last_guidance: Optional[dict[str, Any]] = None
    last_parsed: list[dict[str, Any]] = field(default_factory=list)
    last_candidates: list[dict[str, Any]] = field(default_factory=list)
    last_constraints: list[dict[str, Any]] = field(default_factory=list)
    driver_pos: Optional[dict[str, float]] = None
    events: list[dict[str, Any]] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def is_expired(self, now: Optional[float] = None) -> bool:
        t = time.time() if now is None else now
        return (t - self.updated_at) > CALL_TTL_SECONDS

    def touch(self) -> None:
        self.updated_at = time.time()

    def to_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "customer_lang": self.customer_lang,
            "driver_lang": self.driver_lang,
            "pin": self.pin,
            "pin_confirmed": self.pin_confirmed,
            "customer_name": self.customer_name,
            "digipin": self.digipin,
            "confidence": self.confidence,
            "customer_phrase": self.customer_phrase,
            "aliases": self.aliases,
            "last_guidance": self.last_guidance,
            "driver_pos": self.driver_pos,
            "events": self.events,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


_calls: dict[str, CallState] = {}


def prune_expired(now: Optional[float] = None) -> int:
    t = time.time() if now is None else now
    expired_ids = [cid for cid, st in _calls.items() if st.is_expired(t)]
    for cid in expired_ids:
        del _calls[cid]
    return len(expired_ids)


def create_call(customer_lang: str = "hi", driver_lang: str = "hi") -> CallState:
    prune_expired()
    call_id = str(uuid.uuid4())[:12]
    state = CallState(
        call_id=call_id,
        customer_lang=customer_lang,
        driver_lang=driver_lang,
    )
    _calls[call_id] = state
    return state


def get_call(call_id: str) -> Optional[CallState]:
    prune_expired()
    state = _calls.get(call_id)
    if state and not state.is_expired():
        return state
    return None
