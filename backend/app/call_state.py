"""
Pata Bolo – In-memory Call State store with 30-minute TTL.

Holds per-call state: pin, digipin, confidence, customer_phrase, aliases,
last_guidance, driver_pos, and event list.
Never logs transcripts or exact coordinates.
"""
from __future__ import annotations

import secrets
import time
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
    # Customer location context kept across turns (never logged).
    customer_gps: Optional[dict[str, float]] = None
    area_hint: Optional[str] = None
    guide_pending: bool = False
    # Community layer. caller_hash and home_pin are private: never serialised.
    caller_hash: Optional[str] = None
    home_pin: Optional[dict[str, Any]] = None
    learn_landmarks: list[dict[str, Any]] = field(default_factory=list)
    # A relation estimate is saved separately from the private door pin.  It is
    # only retained for this call so a following "no" can retract that report.
    landmark_estimates: list[dict[str, Any]] = field(default_factory=list)
    voice_guide: Optional[dict[str, Any]] = None
    # The spot the customer pointed out on the map, trusted over the phone's rough fix.
    manual_fix: Optional[dict[str, Any]] = None
    learned: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    subscribers: set = field(default_factory=set, repr=False)
    background: set = field(default_factory=set, repr=False)

    def publish(self, kind: str) -> None:
        """Push the current state to every live subscriber (SSE). Never blocks."""
        if not self.subscribers:
            return
        payload = {"kind": kind, "state": self.to_dict()}
        for queue in list(self.subscribers):
            try:
                if queue.full():
                    queue.get_nowait()
                queue.put_nowait(payload)
            except Exception:
                self.subscribers.discard(queue)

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
            "guide_pending": self.guide_pending,
            "learned": self.learned[-10:],
            "landmark_estimates": self.landmark_estimates[-10:],
            "voice_guide": self.voice_guide is not None,
            "home_saved": self.home_pin is not None,
            "events": self.events[-50:],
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


MAX_CALLS = 2000


def create_call(customer_lang: str = "hi", driver_lang: str = "hi") -> CallState:
    prune_expired()
    while len(_calls) >= MAX_CALLS:
        oldest = min(_calls, key=lambda cid: _calls[cid].updated_at)
        del _calls[oldest]
    # 128-bit unguessable id (the id is the only capability to read a call).
    call_id = secrets.token_urlsafe(16)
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
