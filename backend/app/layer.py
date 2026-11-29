"""
Pata Bolo – The Call Layer (mediation between Customer and Driver).

Rule-based intent classifier first (from lexicon.json), with optional LLM
intent fallback ONLY when rules return OTHER (strict Pydantic schema, 4 s timeout).
Reuses parser, resolver, guidance, memory, readback, and template-based translation.
"""
from __future__ import annotations

import json
import asyncio
import logging
import math
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Literal, Optional

import httpx
from pydantic import BaseModel, ValidationError

from backend.app import community, voice_guide
from backend.app.call_state import CallState
from backend.app.config import settings
from backend.app.deadline import Deadline
from backend.app.digipin_util import encode_digipin, format_digipin
from backend.app.gazetteer import name_quality
from backend.app.geo import haversine
from backend.app.guidance import get_guidance
from backend.app.memory import upsert_alias
from backend.app.neighborhood import get_local_index
from backend.app.offset import estimate_landmark
from backend.app.voice_answers import wants_door_saved
from backend.app.parser import parse_transcript
from backend.app.readback import build_readback
from backend.app.resolver import resolve_location

logger = logging.getLogger(__name__)

_HOME_WORDS = (
    "ghar", "home", "same address", "usual address", "wahi address", "घर", "வீடு", "வீட்டில்",
)
_HOME_MAX_GAP_M = 200.0
_ARRIVAL_MAX_GAP_M = 150.0
_DOOR_MAX_ACC_M = 50.0
# A rough fix still marks an unmapped landmark; its accuracy is stored and later reports refine it.
_MARK_MAX_ACC_M = 500.0
_MANUAL_ACC_M = 10.0

_TEACH_ASK = {
    "hi": "यह जगह नक्शे पर नहीं है। क्या आप अभी अपने दरवाज़े पर हैं? हाँ बोलें, मैं इसे याद रखूँगा।",
    "en": "This place is not on the map yet. Are you at your door now? Say yes and I will remember it.",
    "mr": "ही जागा नकाशावर नाही. तुम्ही आता दारात आहात का? हो म्हणा, मी लक्षात ठेवेन.",
    "ta": "இந்த இடம் வரைபடத்தில் இல்லை. இப்போது உங்கள் வாசலில் இருக்கிறீர்களா? ஆம் சொல்லுங்கள், நினைவில் வைப்பேன்.",
}

async def _voice_roads(state: CallState) -> list[dict[str, Any]]:
    """Roads from the warm local index; empty when it is not ready (never blocks the call)."""
    fix = state.customer_gps or {}
    try:
        index = await get_local_index(float(fix["lat"]), float(fix["lng"]))
    except Exception as exc:
        logger.warning("Road lookup failed (%s)", type(exc).__name__)
        return []
    return [
        item for item in (index or {}).get("elements", [])
        if item.get("type") == "way" and item.get("tags", {}).get("highway") and item.get("geometry")
    ]


async def _save_voice_landmark(state: CallState, guide: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Store (or move) the landmark: the customer's own fix plus the offset they described."""
    fix = state.customer_gps or {}
    estimate = estimate_landmark(
        float(fix["lat"]), float(fix["lng"]), await _voice_roads(state),
        guide.get("direction"), guide.get("distance_m"), guide.get("heading_deg"),
    )
    sigma = math.hypot(float(fix.get("acc", 50.0)), estimate.sigma_m)
    landmark = dict(guide["landmark"])
    landmark["relation"] = "|".join(filter(None, [
        guide.get("direction") or "here",
        f"{round(guide['distance_m'])}m" if guide.get("distance_m") else None,
    ]))
    try:
        learned = await community.observe(
            [landmark], estimate.lat, estimate.lng, sigma, "customer_voice", _learner(state),
        )
    except Exception as exc:  # learning must never break the call
        logger.warning("Saving voice landmark failed (%s)", type(exc).__name__)
        return None
    if not learned:
        return None
    _record_learned(state, learned, None)
    entry = {
        "id": learned[0]["id"], "name": voice_guide.landmark_name(guide),
        "lat": estimate.lat, "lng": estimate.lng, "radius_m": round(sigma),
        "method": estimate.method, "relation": landmark["relation"], "spoken": guide["landmark"],
        "guide": guide,
    }
    state.landmark_estimates = [entry]
    return entry


def _unmapped_landmark(parsed: list[dict[str, Any]], resolved: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The named place the customer mentioned that no map candidate matches by name."""
    named = [lm for lm in parsed if community.learnable(lm)]
    status = resolved.get("status")
    if not named or status not in ("teach", "no_match", "low_confidence"):
        return None
    if status == "low_confidence":
        if not resolved.get("candidates"):
            return None
        names = [str(c.get("name") or "") for c in resolved.get("candidates", [])]
        if any(name_quality(str(lm.get("name_query") or lm["text"]), [n]) >= 0.8 for lm in named for n in names if n):
            return None  # it is on the map; the customer only has to confirm which
    return named[0]


async def _mark_unmapped(
    state: CallState, landmark: dict[str, Any], heading_deg: Optional[float], use_fixture: bool,
    deadline: Deadline, trace: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
    """
    Mark the landmark straight away from the live fix, send the door to the driver,
    and ask one question to refine which side it is on.
    """
    guide = voice_guide.start(landmark, heading_deg)
    entry = await _save_voice_landmark(state, guide)
    # A later "yes, my door" or arrival must not re-learn this landmark at the door.
    state.learn_landmarks = [p for p in state.learn_landmarks if p.get("name_query") != landmark.get("name_query")]
    fix = state.customer_gps or {}
    accuracy = float(fix.get("acc", 50.0))
    state.pin = {
        "lat": float(fix["lat"]), "lng": float(fix["lng"]),
        "radius_m": max(10, min(500, int(round(accuracy)))),
        "place_name": voice_guide.landmark_name(guide), "relation_phrase": "your live location",
    }
    state.digipin = format_digipin(encode_digipin(state.pin["lat"], state.pin["lng"]))
    state.confidence = 0.8 if accuracy <= _DOOR_MAX_ACC_M else 0.5
    state.pin_confirmed = True
    state.pending_resolution = None
    state.awaiting_customer_location = False
    state.last_guidance = await _guide_to_resolved_pin(
        state, state.pin, state.customer_phrase, use_fixture, deadline, trace,
    )
    payload = _build_notify_payload(state, state.last_guidance)
    actions = [{"to": "driver", "kind": "notify", "text": payload["body"], "lang": state.driver_lang, "payload": payload}]
    if guide["ask"]:
        state.voice_guide = guide
        actions.append({
            "to": "customer", "kind": "ask", "lang": state.customer_lang,
            "text": voice_guide.question(guide, state.customer_lang), "payload": {"voice_guide": True},
        })
    else:
        actions.append({
            "to": "customer", "kind": "speak", "lang": state.customer_lang,
            "text": voice_guide.saved_text(guide, state.customer_lang), "payload": {},
        })
    trace.append({
        "step": "voice_guide", "ms": 0.0, "detail": "marked from live location",
        "data": {"asked": guide["ask"], "accuracy_m": round(accuracy), "saved": entry is not None},
    })
    return actions, entry


async def _voice_turn(
    state: CallState, text: str, lang: str, use_fixture: bool, trace: list[dict[str, Any]],
) -> dict[str, Any]:
    """The customer's answer to "front, left or right?": move, keep or remove the landmark."""
    started = time.perf_counter()
    learned_before = len(state.learned)
    guide = state.voice_guide
    outcome = voice_guide.advance(guide, text, lang)
    entry: Optional[dict[str, Any]] = None
    kind = "speak"
    if outcome == "again":
        kind, reply = "ask", voice_guide.question(guide, state.customer_lang, again=True)
    else:
        state.voice_guide = None
        if outcome == "update":
            entry = await _save_voice_landmark(state, guide)
        elif outcome == "drop" and state.landmark_estimates:
            try:
                await community.retract(int(state.landmark_estimates[-1]["id"]), _learner(state))
            except Exception as exc:
                logger.warning("Landmark retraction failed (%s)", type(exc).__name__)
            state.landmark_estimates = []
        reply = (voice_guide.removed_text(state.customer_lang) if outcome == "drop"
                 else voice_guide.saved_text(guide, state.customer_lang))
    actions = [{
        "to": "customer", "kind": kind, "lang": state.customer_lang, "text": reply,
        "payload": {"voice_guide": True} if kind == "ask" else {},
    }]
    trace.append({"step": "voice_guide", "ms": 0.0, "detail": outcome,
                  "data": {"heard": text.strip(), "outcome": outcome}})
    state.touch()
    state.events.append({
        "ts": time.time(), "speaker": "customer", "lang": lang, "intent": "VOICE_GUIDE", "status": "ok",
        "actions": [{"to": "customer", "kind": kind, "lang": state.customer_lang}],
    })
    state.publish("utterance")
    return {
        "call_id": state.call_id, "intent": "VOICE_GUIDE", "entities": {},
        "status": "asking" if kind == "ask" else "ok",
        "pin": state.pin, "digipin": state.digipin, "confidence": state.confidence,
        "candidates": [], "constraints": [], "alternatives": [], "guide_pending": state.guide_pending,
        "learned": state.learned[learned_before:], "landmark_estimate": entry,
        "landmark_removed": outcome == "drop", "home_saved": state.home_pin is not None,
        "voice_guide": state.voice_guide is not None,
        "timings_ms": {"total": round((time.perf_counter() - started) * 1000, 1)},
        "actions": actions, "trace": trace, "using_demo_data": use_fixture,
    }


_LEADING_NO = re.compile(r"^\s*(?:nahi|nahin|no|नहीं|नाही|illa|இல்லை)[,.!\s]+", re.IGNORECASE)


def _corrected_fix(state: CallState, gps: Optional[dict[str, float]]) -> Optional[dict[str, float]]:
    """The spot the customer pointed out, while the phone still reports the same rough place."""
    manual = state.manual_fix
    if not manual:
        return None
    device = manual.get("device")
    if gps and device:
        moved = haversine(device["lat"], device["lng"], gps["lat"], gps["lng"])
        if moved > max(150.0, float(device.get("acc", 0.0)) + float(gps.get("acc", 0.0))):
            state.manual_fix = None  # they really moved: trust the phone again
            return None
    return {"lat": manual["lat"], "lng": manual["lng"], "acc": manual["acc"]}


async def _move_to_corrected_spot(state: CallState, lat: float, lng: float) -> Optional[dict[str, Any]]:
    """Remember the dragged spot as the customer's location and move any landmark marked from it."""
    device = (state.manual_fix or {}).get("device") or state.customer_gps
    state.manual_fix = {"lat": lat, "lng": lng, "acc": _MANUAL_ACC_M, "device": device}
    state.customer_gps = {"lat": lat, "lng": lng, "acc": _MANUAL_ACC_M}
    marked = state.landmark_estimates[-1] if state.landmark_estimates else None
    if not marked or not marked.get("guide"):
        return None
    try:
        await community.retract(int(marked["id"]), _learner(state))
    except Exception as exc:
        logger.warning("Moving landmark failed (%s)", type(exc).__name__)
        return None
    return await _save_voice_landmark(state, marked["guide"])


_DOOR_SAVED = {
    "hi": "ठीक है, यह जगह आपके दरवाज़े के रूप में सेव हो गई। सिर्फ़ आप इसे देख सकते हैं।",
    "en": "Done. This spot is saved as your door. Only you can see it.",
    "mr": "ठीक आहे, ही जागा तुमचे दार म्हणून जतन केली. फक्त तुम्हाला दिसेल.",
    "ta": "சரி, இந்த இடம் உங்கள் வாசலாக சேமிக்கப்பட்டது. உங்களுக்கு மட்டுமே தெரியும்.",
}
_DOOR_NOT_SAVED = {
    "no_place": {
        "hi": "पहले अपनी जगह बताइए, फिर सेव करने को कहिए।",
        "en": "Tell me where you are first, then ask me to save it.",
        "mr": "आधी तुमची जागा सांगा, मग जतन करायला सांगा.",
        "ta": "முதலில் நீங்கள் எங்கே இருக்கிறீர்கள் என்று சொல்லுங்கள், பிறகு சேமிக்கச் சொல்லுங்கள்.",
    },
    "no_device": {
        "hi": "इस फ़ोन पर दरवाज़ा सेव नहीं हो सकता।",
        "en": "I cannot save a door on this phone.",
        "mr": "या फोनवर दार जतन करता येत नाही.",
        "ta": "இந்த ஃபோனில் வாசலைச் சேமிக்க முடியாது.",
    },
}


async def _save_door_turn(state: CallState, text: str, lang: str, trace: list[dict[str, Any]]) -> dict[str, Any]:
    """The customer asked, in their own words, to save where they are as their door."""
    learned_before = len(state.learned)
    spot = state.pin if state.pin and state.pin_confirmed else state.customer_gps
    home = None
    reason = "no_place" if not spot else "no_device" if not state.caller_hash else None
    if reason is None:
        try:
            home = await community.save_home(
                state.caller_hash, float(spot["lat"]), float(spot["lng"]),
                state.customer_phrase, state.customer_lang,
            )
        except Exception as exc:
            logger.warning("Saving door failed (%s)", type(exc).__name__)
        if home:
            _record_learned(state, [], home)
        else:
            reason = "no_device"
    reply = _DOOR_SAVED if home else _DOOR_NOT_SAVED[reason]
    actions = [{"to": "customer", "kind": "speak", "lang": state.customer_lang,
                "text": reply.get(state.customer_lang, reply["en"]), "payload": {}}]
    trace.append({"step": "save_door", "ms": 0.0, "detail": "saved" if home else reason, "data": {"saved": bool(home)}})
    state.touch()
    state.events.append({"ts": time.time(), "speaker": "customer", "lang": lang, "intent": "SAVE_DOOR",
                         "status": "ok", "actions": [{"to": "customer", "kind": "speak", "lang": state.customer_lang}]})
    state.publish("learned" if home else "utterance")
    return {
        "call_id": state.call_id, "intent": "SAVE_DOOR", "entities": {}, "status": "ok" if home else "not_saved",
        "pin": state.pin, "digipin": state.digipin, "confidence": state.confidence,
        "candidates": [], "constraints": [], "alternatives": [], "guide_pending": state.guide_pending,
        "learned": state.learned[learned_before:], "landmark_estimate": None,
        "voice_guide": state.voice_guide is not None, "home_saved": state.home_pin is not None,
        "timings_ms": {"total": 0.0}, "actions": actions, "trace": trace, "using_demo_data": False,
    }


def _says_home(text: str, parsed: list[dict[str, Any]]) -> bool:
    """True when the customer means their saved door, not some named landmark."""
    norm = text.casefold()
    if not any(word in norm for word in _HOME_WORDS):
        return False
    return not any(community.learnable(lm) and "home" not in lm["text"] for lm in parsed
                   if not any(word in lm["text"] for word in _HOME_WORDS))


def _home_is_plausible(state: CallState) -> bool:
    """A saved door is used unless the customer's live fix says they are somewhere else."""
    home, fix = state.home_pin, state.customer_gps
    if not home:
        return False
    if not fix:
        return True
    gap = haversine(home["lat"], home["lng"], fix["lat"], fix["lng"])
    return gap <= _HOME_MAX_GAP_M + min(float(fix.get("acc", 50.0)), 100.0)


def _home_resolution(state: CallState) -> dict[str, Any]:
    home = state.home_pin or {}
    candidate = {
        "name": "Saved door", "lat": home["lat"], "lng": home["lng"], "score": 1.0,
        "source": "home_pin", "chosen": True,
        "score_components": {"confirmations": home.get("confirmations", 1)},
    }
    return {
        "status": "ok",
        "pin": {"lat": home["lat"], "lng": home["lng"], "radius_m": 15},
        "digipin": home["digipin"],
        "confidence": 0.95,
        "candidates": [candidate],
        "constraints": [],
        "alternatives": [],
        "chosen_candidate": candidate,
        "relation_phrase": home.get("directions_text", ""),
        "readback": {"text": "", "lang": state.customer_lang},
        "overpass_source": "home_pin",
        "candidate_sources": ["home_pin"],
    }


def _learner(state: CallState) -> str:
    return state.caller_hash or community.anonymous_hash(state.call_id)


async def learn_from_confirmation(state: CallState) -> None:
    """Customer said "yes, this is it": learn from their own live fix, never from map data."""
    fix, pin = state.customer_gps, state.pin
    if not fix or not pin or float(fix.get("acc", 999.0)) > _DOOR_MAX_ACC_M:
        return
    if haversine(fix["lat"], fix["lng"], pin["lat"], pin["lng"]) > _ARRIVAL_MAX_GAP_M:
        return
    try:
        learned = await community.observe(
            state.learn_landmarks, fix["lat"], fix["lng"], float(fix["acc"]), "customer_gps", _learner(state),
        )
    except Exception as exc:  # learning must never break the call
        logger.warning("Learning from confirmation failed (%s)", type(exc).__name__)
        return
    _record_learned(state, learned, None)


async def record_arrival(state: CallState, lat: float, lng: float) -> dict[str, Any]:
    """Driver reached the door: the strongest evidence for the landmark and the home pin."""
    if not state.pin or not state.pin_confirmed:
        return {"ok": False, "reason": "no_confirmed_pin", "learned": []}
    if haversine(lat, lng, state.pin["lat"], state.pin["lng"]) > _ARRIVAL_MAX_GAP_M:
        return {"ok": False, "reason": "driver_not_at_pin", "learned": []}
    try:
        learned = await community.observe(
            state.learn_landmarks, lat, lng, 15.0, "driver_arrival", _learner(state),
        )
        # Arrival proves the order was real; a voice-placed landmark is trusted without moving.
        for entry in state.landmark_estimates:
            if entry.get("spoken"):
                learned += await community.observe(
                    [entry["spoken"]], entry["lat"], entry["lng"], float(entry["radius_m"]),
                    "driver_arrival", _learner(state),
                )
        # A door the customer saved is sharpened by the driver reaching it; a pickup
        # somewhere else never becomes a door.
        home = None
        saved = state.home_pin
        if saved and haversine(lat, lng, saved["lat"], saved["lng"]) <= _ARRIVAL_MAX_GAP_M:
            home = await community.save_home(
                state.caller_hash, lat, lng, state.customer_phrase, state.customer_lang, weight=2.0,
            )
    except Exception as exc:
        logger.warning("Learning from arrival failed (%s)", type(exc).__name__)
        return {"ok": False, "reason": "storage_error", "learned": []}
    entries = _record_learned(state, learned, home)
    state.publish("learned")
    return {"ok": True, "reason": "learned", "learned": entries}


def _record_learned(
    state: CallState, landmarks: list[dict[str, Any]], home: Optional[dict[str, Any]],
) -> list[dict[str, Any]]:
    entries = [
        {"kind": "landmark", "name": item["name"], "confirmations": item["confirmations"], "status": item["status"]}
        for item in landmarks
    ]
    if home:
        state.home_pin = home
        entries.append({"kind": "home", "name": "Your door", "confirmations": home["confirmations"], "status": "private"})
    state.learned.extend(entries)
    del state.learned[:-20]
    return entries


# Fixes worse than this (desktop Wi-Fi/IP geolocation) are treated as coarse:
# usable to centre a wide search, never stored over a precise phone fix.
_MAX_USEFUL_GPS_ACC_M = 1000.0

_LEXICON_PATH = Path(__file__).parent / "lexicon.json"
with _LEXICON_PATH.open(encoding="utf-8") as _f:
    _LEXICON: dict = json.load(_f)

_INTENTS_LEXICON: dict[str, dict[str, list[str]]] = _LEXICON.get("intents", {})

IntentName = Literal[
    "LOCATE_CUSTOMER",
    "ASK_LOCATION",
    "ASK_DISTANCE",
    "REPEAT",
    "CONFIRM",
    "DENY",
    "ARRIVED",
    "GUIDE_CUSTOMER",
    "OTHER",
]

# ── Template-based translation (structured, never free-text MT) ───────────────
_ASK_CUSTOMER_WHERE = {
    "hi": "ड्राइवर पूछ रहे हैं आप कहाँ हैं। कृपया पास का कोई लैंडमार्क बोलें।",
    "en": "The driver is asking where you are. Please name a nearby landmark.",
    "mr": "ड्रायव्हर विचारत आहेत आपण कुठे आहात. कृपया जवळची खूण सांगा.",
    "ta": "ஓட்டுநர் நீங்கள் எங்கே இருக்கிறீர்கள் என்று கேட்கிறார். அருகிலுள்ள அடையாளத்தைச் சொல்லுங்கள்.",
}

_DRIVER_LOCATION_PREFIX = {
    "hi": "ग्राहक {landmark} बता रहे हैं। {cue}",
    "en": "Customer is at {landmark}. {cue}",
    "mr": "ग्राहक {landmark} येथे आहेत. {cue}",
    "ta": "வாடிக்கையாளர் {landmark} அருகில் உள்ளார். {cue}",
}

_DISTANCE_ETA_TMPL = {
    "hi": "पिन लगभग {dist} मीटर दूर है, करीब {mins} मिनट लगेंगे।",
    "en": "The pin is about {dist} metres away, roughly {mins} minute(s).",
    "mr": "पिन सुमारे {dist} मीटर दूर आहे, अंदाजे {mins} मिनिटे लागतील.",
    "ta": "பின் சுமார் {dist} மீட்டர் தூரத்தில் உள்ளது, சுமார் {mins} நிமிடம் ஆகும்.",
}

_ARRIVED_ASK_CUSTOMER = {
    "hi": "ड्राइवर पहुँच गए हैं। क्या आप सही जगह पर हैं?",
    "en": "The driver has arrived. Have you met at the right spot?",
    "mr": "ड्रायव्हर पोहोचले आहेत. ते बरोबर ठिकाणी आहेत का?",
    "ta": "ஓட்டுநர் வந்துவிட்டார். சரியான இடத்தில் இருக்கிறீர்களா?",
}

_CONFIRMED_TMPL = {
    "hi": "पिन पक्का हो गया। ड्राइवर को भेज दिया है।",
    "en": "Pin confirmed and sent to the driver.",
    "mr": "पिन पक्का झाला. ड्रायव्हरला पाठवला आहे.",
    "ta": "பின் உறுதி செய்யப்பட்டு ஓட்டுநருக்கு அனுப்பப்பட்டது.",
}

_DENY_ASK_WHICH = {
    "hi": "कौन सा लैंडमार्क गलत है? सही जगह चुनें या फिर से बोलें।",
    "en": "Which landmark is wrong? Pick a match or speak again.",
    "mr": "कोणती खूण चुकीची आहे? योग्य ठिकाण निवडा किंवा पुन्हा बोला.",
    "ta": "எந்த அடையாளம் தவறு? சரியானதைத் தேர்ந்தெடுக்கவும் அல்லது மீண்டும் பேசவும்.",
}

_NO_PIN_FOR_DISTANCE = {
    "hi": "अभी पिन नहीं मिला है। ग्राहक से जगह पूछी गई है।",
    "en": "Pin is not set yet. Asked the customer for their location.",
    "mr": "अजून पिन मिळालेला नाही. ग्राहकाला ठिकाण विचारले आहे.",
    "ta": "இன்னும் பின் கிடைக்கவில்லை. வாடிக்கையாளரிடம் இடம் கேட்கப்பட்டது.",
}

_NOTIFY_LOCATION_TITLE = {
    "hi": "{customer_name} की जगह",
    "en": "{customer_name}'s location",
    "mr": "{customer_name} यांचे ठिकाण",
    "ta": "{customer_name} இருக்கும் இடம்",
}

_ASKING_CUSTOMER_DRIVER_MSG = {
    "hi": "ग्राहक से पूछ रहे हैं",
    "en": "Asking the customer",
    "mr": "ग्राहकाला विचारत आहे",
    "ta": "வாடிக்கையாளரிடம் கேட்கிறோம்",
}

_ASK_CUSTOMER_MAP_OR_OPTIONS = {
    "hi": "Landmark saaf nahi mila. Map par jagah chunein ya paas ka option chunein.",
    "en": "I could not confirm that landmark. Tap the map or choose a nearby match.",
    "mr": "खूण खात्रीने सापडली नाही. नकाशावर जागा निवडा किंवा जवळचा पर्याय निवडा.",
    "ta": "அடையாளத்தை உறுதிப்படுத்த முடியவில்லை. வரைபடத்தில் இடத்தைத் தொடவும் அல்லது அருகிலுள்ளதைத் தேர்ந்தெடுக்கவும்.",
}

_GUIDE_CUSTOMER_STUB = {
    "hi": "यह सुविधा अभी उपलब्ध नहीं है।",
    "en": "This feature is not available yet.",
    "mr": "ही सुविधा अद्याप उपलब्ध नाही.",
    "ta": "இந்த வசதி இன்னும் கிடைக்கவில்லை.",
}

_LOCATION_LINK_READY = {
    "hi": "ग्राहक की लोकेशन साझा है। नक्शा खोलें।",
    "en": "Customer location is shared. Open the map.",
    "mr": "ग्राहकाचे ठिकाण शेअर केले आहे. नकाशा उघडा.",
    "ta": "வாடிக்கையாளர் இடம் பகிரப்பட்டது. வரைபடத்தைத் திறக்கவும்.",
}

_NO_DRIVER_POSITION = {
    "hi": "ड्राइवर की लोकेशन उपलब्ध नहीं है।",
    "en": "Driver location is not available yet.",
    "mr": "ड्रायव्हरचे ठिकाण अजून उपलब्ध नाही.",
    "ta": "ஓட்டுநரின் இடம் இன்னும் கிடைக்கவில்லை.",
}


class _LLMIntentResult(BaseModel):
    intent: IntentName = "OTHER"
    entities: dict[str, Any] = {}


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower().strip()


def _matches_phrase(norm_text: str, phrase: str) -> bool:
    p = _norm(phrase)
    if not p:
        return False
    if norm_text == p:
        return True
    # Whole-phrase boundary check so short tokens like "no"/"ho" don't match substrings
    pattern = r"(?<!\w)" + re.escape(p) + r"(?!\w)"
    return bool(re.search(pattern, norm_text, flags=re.UNICODE))


def classify_intent_rules(
    text: str,
    lang: str,
    speaker: str = "customer",
    awaiting_customer_location: bool = False,
) -> tuple[IntentName, dict[str, Any]]:
    """
    Rule-based intent classification across hi/Hinglish, en, mr, ta.
    """
    norm = _norm(text)
    if speaker == "customer" and awaiting_customer_location:
        # A bare "haan" / "nahi" answers the question on screen; it is not a place.
        for intent_name in ("CONFIRM", "DENY"):
            for l_code in ("hi", "en", "mr", "ta"):
                for ph in _INTENTS_LEXICON.get(l_code, {}).get(intent_name, []):
                    if norm.strip(" .!।") == _norm(ph):
                        return intent_name, {"matched_phrase": ph, "matched_lang": l_code}
        return "LOCATE_CUSTOMER", {
            "landmarks": parse_transcript(text, lang),
            "context_override": "driver_just_asked_location",
        }
    if not norm:
        return "OTHER", {}

    # Search active language first, then other languages (handles Hinglish/code-switching)
    ordered_langs = [lang] + [candidate_lang for candidate_lang in ("hi", "en", "mr", "ta") if candidate_lang != lang]
    priority_order: list[IntentName] = [
        "ARRIVED",
        "ASK_DISTANCE",
        "ASK_LOCATION",
        "REPEAT",
        "DENY",
        "CONFIRM",
    ]

    for intent_name in priority_order:
        for l_code in ordered_langs:
            phrases = _INTENTS_LEXICON.get(l_code, {}).get(intent_name, [])
            for ph in phrases:
                if _matches_phrase(norm, ph):
                    return intent_name, {"matched_phrase": ph, "matched_lang": l_code}

    # Check if utterance contains landmark / spatial description
    parsed = parse_transcript(text, lang)
    has_spatial_marker = any(
        any(m.lower() in norm for m in markers)
        for l_code in ordered_langs
        for markers in _LEXICON.get(l_code, {}).values()
        if isinstance(markers, list)
    )
    if parsed and (speaker == "customer" or has_spatial_marker or parsed[0].get("category")):
        # Single non-landmark small-talk words without category/spatial marker shouldn't trigger LOCATE
        if len(norm.split()) >= 2 or parsed[0].get("category") or has_spatial_marker:
            return "LOCATE_CUSTOMER", {"landmarks": parsed}

    return "OTHER", {}


async def _llm_classify_intent(text: str, lang: str, speaker: str) -> tuple[IntentName, dict[str, Any]]:
    """Optional LLM intent classifier when rule parser returns OTHER. 4s timeout, strict schema."""
    if not settings.has_llm:
        return "OTHER", {}

    prompt = (
        "Classify this phone-call utterance between a customer and a delivery driver in India.\n"
        "Allowed intents: LOCATE_CUSTOMER, ASK_LOCATION, ASK_DISTANCE, REPEAT, CONFIRM, DENY, ARRIVED, OTHER.\n"
        "Return ONLY JSON: {\"intent\": \"...\", \"entities\": {}}.\n"
        f"Speaker: {speaker}\nLanguage: {lang}\nUtterance: {text}"
    )

    try:
        raw = ""
        if settings.gemini_api_key:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-2.0-flash:generateContent?key={settings.gemini_api_key}"
            )
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.0, "maxOutputTokens": 128},
            }
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        elif settings.openrouter_api_key:
            url = "https://openrouter.ai/api/v1/chat/completions"
            headers = {"Authorization": f"Bearer {settings.openrouter_api_key}"}
            payload = {
                "model": "google/gemini-flash-1.5",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.0,
            }
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                raw = resp.json()["choices"][0]["message"]["content"]

        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return "OTHER", {}
        validated = _LLMIntentResult.model_validate_json(match.group())
        return validated.intent, validated.entities
    except (Exception, ValidationError) as exc:
        logger.warning("LLM intent fallback to OTHER: %s", exc)
        return "OTHER", {}


def _format_structured_landmark_summary(
    parsed: list[dict[str, Any]],
    lang: str,
) -> str:
    """Template-based structured translation of landmarks into hi/en/mr/ta."""
    if not parsed:
        return ""
    matched_fake = [{"landmark": lm, "best": {"name": lm["text"]}} for lm in parsed]
    return build_readback(matched_fake, lang)


async def _guide_to_resolved_pin(
    state: CallState,
    pin: dict[str, Any],
    customer_phrase: str,
    use_fixture: bool,
    deadline: Optional[Deadline] = None,
    trace: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Build route guidance from the driver's actual fix or provide a link-ready cue.

    Live routing (OSRM) is a public best-effort service and is not needed to show
    the pin, so it runs in the background: the driver gets the pin and a cue now,
    and the turn-by-turn route arrives over the call's event stream.
    """
    if state.driver_pos and not use_fixture:
        _schedule_background_guidance(state, pin, customer_phrase)
        cue = _LOCATION_LINK_READY.get(state.driver_lang, _LOCATION_LINK_READY["en"])
        if trace is not None:
            trace.append({
                "step": "guidance",
                "ms": 0.0,
                "detail": "route computing in background; pin delivered first",
                "data": {"guide_pending": True},
            })
        return {
            "steps": [{
                "text": cue, "alt_text": cue, "lat": pin["lat"], "lng": pin["lng"],
                "landmark": pin.get("place_name"), "distance_m": None,
            }],
            "distance_m": None,
            "route_coords": [],
            "pending": True,
        }
    if state.driver_pos:
        return await get_guidance(
            from_lat=state.driver_pos["lat"],
            from_lng=state.driver_pos["lng"],
            to_lat=pin["lat"],
            to_lng=pin["lng"],
            lang=state.driver_lang,
            customer_phrase=customer_phrase,
            use_fixture=use_fixture,
            deadline=deadline,
            trace=trace,
        )
    cue = _LOCATION_LINK_READY.get(state.driver_lang, _LOCATION_LINK_READY["en"])
    return {
        "steps": [{
            "text": cue,
            "alt_text": cue,
            "lat": pin["lat"],
            "lng": pin["lng"],
            "landmark": pin.get("place_name"),
            "distance_m": None,
        }],
        "distance_m": None,
        "route_coords": [],
    }


def _schedule_background_guidance(state: CallState, pin: dict[str, Any], customer_phrase: str) -> None:
    for task in list(state.background):
        if not task.done():
            task.cancel()
    state.guide_pending = True
    target = (pin["lat"], pin["lng"])

    async def run() -> None:
        try:
            driver = state.driver_pos or {}
            guide = await get_guidance(
                from_lat=driver["lat"], from_lng=driver["lng"],
                to_lat=target[0], to_lng=target[1],
                lang=state.driver_lang, customer_phrase=customer_phrase,
                use_fixture=False, deadline=Deadline.after(7.0), trace=None,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Background guidance failed (%s)", type(exc).__name__)
            guide = None
        # Only apply if the pin did not change while routing.
        if state.pin and (state.pin["lat"], state.pin["lng"]) == target:
            if guide:
                state.last_guidance = guide
            state.guide_pending = False
            state.publish("guide")
        else:
            state.guide_pending = False

    task = asyncio.create_task(run(), name=f"guide-{state.call_id}")
    state.background.add(task)
    task.add_done_callback(state.background.discard)


def _build_notify_payload(state: CallState, guide: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Create the sole driver-delivery object from the confirmed call-state pin."""
    if not state.pin or not state.digipin:
        raise ValueError("A confirmed call-state pin is required for driver delivery")
    first_step = guide["steps"][0]["text"] if guide and guide.get("steps") else ""
    distance_m = None
    if state.driver_pos:
        distance_m = int(haversine(
            state.driver_pos["lat"], state.driver_pos["lng"],
            state.pin["lat"], state.pin["lng"],
        ))
    notify_title = _NOTIFY_LOCATION_TITLE.get(
        state.driver_lang, _NOTIFY_LOCATION_TITLE["en"]
    ).format(customer_name=state.customer_name)
    return {
        "title": notify_title,
        "body": first_step,
        "distance_m": distance_m,
        "lat": state.pin["lat"],
        "lng": state.pin["lng"],
        "radius_m": state.pin["radius_m"],
        "digipin": state.digipin,
        "confidence": state.confidence,
        "place_name": state.pin.get("place_name"),
        "relation_phrase": state.pin.get("relation_phrase"),
        "candidates": state.last_candidates,
        "constraints": state.last_constraints,
        "link": f"/d/{state.digipin}",
        "guide": guide,
    }


async def process_utterance(
    state: CallState,
    speaker: Literal["customer", "driver"],
    text: str,
    lang: str,
    gps: Optional[dict[str, float]] = None,
    driver_pos: Optional[dict[str, float]] = None,
    use_fixture: Optional[bool] = None,
    deadline: Optional[Deadline] = None,
    area_hint: Optional[str] = None,
    heading_deg: Optional[float] = None,
) -> dict[str, Any]:
    """
    Process a single utterance in a simulated call and return intent, entities,
    status, actions, and step-by-step trace timings.
    """
    state.touch()
    turn_started = time.perf_counter()
    deadline = deadline or Deadline.after(8.0)
    if driver_pos:
        state.driver_pos = driver_pos
    # Customer location context persists across turns: a phone fix is sent once
    # (or refreshed), coarse desktop/IP fixes are ignored, and a spoken locality
    # ("Andheri mein") is remembered for later turns.
    if speaker == "customer":
        if gps and float(gps.get("acc", 50.0)) <= _MAX_USEFUL_GPS_ACC_M:
            state.customer_gps = dict(gps)
        elif gps:
            # A coarse (desktop/IP) fix never replaces a precise one; on its own it
            # only centres a wide search (the resolver caps its radius and prior).
            gps = dict(state.customer_gps) if state.customer_gps else {**gps, "acc": min(float(gps["acc"]), 2500.0)}
        if gps is None and state.customer_gps:
            gps = dict(state.customer_gps)
        corrected = _corrected_fix(state, gps)
        if corrected:
            gps, state.customer_gps = corrected, dict(corrected)
        if area_hint:
            state.area_hint = area_hint.strip()[:80] or None

    fixture_flag = settings.use_demo_fixture if use_fixture is None else use_fixture
    trace: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    trace.append({
        "step": "utterance",
        "ms": 0.0,
        "detail": f"{speaker} ({lang})",
        "data": {"transcript": text, "speaker": speaker, "language": lang},
    })
    trace.append({
        "step": "gps",
        "ms": 0.0,
        "detail": (
            f"{gps.get('acc', 'unknown')} m accuracy" if gps else "no customer GPS fix"
        ),
        "data": {"accuracy_m": gps.get("acc") if gps else None},
    })

    # Only words like "save this as my door" store a door; nothing is saved silently.
    if speaker == "customer" and wants_door_saved(text):
        return await _save_door_turn(state, text, lang, trace)

    # A guide owns short answers until the caller supplies a new location phrase.
    # This keeps "across", "20 steps", and "yes" out of ordinary intent parsing.
    relocating = False
    if speaker == "customer" and state.voice_guide:
        named = any(community.learnable(item) for item in parse_transcript(text, lang))
        if not voice_guide.is_new_location(text, lang, named):
            return await _voice_turn(state, text, lang, fixture_flag, trace)
        state.voice_guide = None
        relocating = True

    # Step 1: Intent classification
    t0 = time.perf_counter()
    learned_before = len(state.learned)
    context_override = speaker == "customer" and state.awaiting_customer_location
    intent, entities = classify_intent_rules(
        text,
        lang,
        speaker=speaker,
        awaiting_customer_location=context_override,
    )
    if context_override:
        state.awaiting_customer_location = False
    if relocating:
        # "Nahi, main station ke paas hoon" is a new location, not only a "no".
        intent = "LOCATE_CUSTOMER"
        entities = {"landmarks": parse_transcript(_LEADING_NO.sub("", text), lang)}
    used_llm = False
    if intent == "OTHER" and settings.has_llm:
        try:
            llm_timeout = deadline.timeout_for(4.0)
            llm_intent, llm_entities = await asyncio.wait_for(
                _llm_classify_intent(text, lang, speaker),
                timeout=llm_timeout,
            )
        except asyncio.TimeoutError:
            llm_intent, llm_entities = "OTHER", {}
        if llm_intent != "OTHER":
            intent, entities = llm_intent, llm_entities
            used_llm = True
    intent_ms = round((time.perf_counter() - t0) * 1000, 1)
    trace.append({
        "step": "intent",
        "ms": intent_ms,
        "detail": f"{intent} ({'llm' if used_llm else 'rules'})",
        "data": {
            "intent": intent,
            "classifier": "llm" if used_llm else "rules",
            "context_override": context_override,
            "entities": entities,
        },
    })

    result_status = "ok"
    pin_out = state.pin
    digipin_out = state.digipin
    confidence_out = state.confidence
    candidates_out: list[dict[str, Any]] = []
    constraints_out: list[dict[str, Any]] = []
    alternatives_out: list[dict[str, Any]] = []
    landmark_estimate: Optional[dict[str, Any]] = None
    resolve_ms: Optional[float] = None

    if intent == "LOCATE_CUSTOMER":
        t_lm = time.perf_counter()
        parsed = entities.get("landmarks")
        if parsed is None:
            parsed = parse_transcript(text, lang)
        lm_ms = round((time.perf_counter() - t_lm) * 1000, 1)
        trace.append({
            "step": "landmarks",
            "ms": lm_ms,
            "detail": ", ".join(p["text"] for p in parsed) if parsed else "none",
            "data": {
                "landmarks": [
                    {
                        "text": p.get("text"),
                        "name_query": p.get("name_query"),
                        "relation": p.get("relation"),
                        "category": p.get("category"),
                    }
                    for p in parsed
                ],
            },
        })

        # A new location phrase invalidates any previous pin before retrieval begins.
        state.pin = None
        state.pin_confirmed = False
        state.pending_resolution = None
        state.digipin = None
        state.confidence = 0.0
        state.last_guidance = None
        state.customer_phrase = text
        state.learn_landmarks = parsed
        state.landmark_estimates = []
        state.voice_guide = None
        state.last_parsed = parsed
        state.last_candidates = []
        state.last_constraints = []
        pin_out = None
        digipin_out = None
        confidence_out = 0.0

        spoken_area = next(
            (str(p.get("extras", {}).get("area_hint")) for p in parsed if p.get("extras", {}).get("area_hint")),
            None,
        )
        if spoken_area:
            state.area_hint = spoken_area
        t_res = time.perf_counter()
        use_home = _says_home(text, parsed) and _home_is_plausible(state)
        resolved = _home_resolution(state) if use_home else await resolve_location(
            parsed=parsed,
            gps=gps,
            lang=lang,
            whisper=False,
            area_hint=state.area_hint,
            use_fixture=fixture_flag,
            trace=trace,
            deadline=deadline,
            # The call's warm-up prefetch started at call creation; wait briefly for it.
            local_wait_s=min(1.5, max(0.0, deadline.remaining - 4.0)),
            caller=_learner(state),
        )
        res_ms = round((time.perf_counter() - t_res) * 1000, 1)
        resolve_ms = res_ms
        alternatives_out = resolved.get("alternatives", []) or []

        candidates_out = resolved.get("candidates", [])
        constraints_out = resolved.get("constraints", [])
        trace.append({
            "step": "candidates",
            "ms": res_ms,
            "detail": f"{len(candidates_out)} match(es) ({resolved.get('overpass_source', 'live')})",
            "data": {
                "source": resolved.get("overpass_source", "live"),
                "sources": resolved.get("candidate_sources", []),
                "count_returned": len(candidates_out),
                "fixture_notice": resolved.get("using_demo_data", False),
                "candidates": candidates_out,
            },
        })
        trace.append({
            "step": "resolver_total",
            "ms": res_ms,
            "detail": f"{len(candidates_out)} candidate(s); {resolved.get('status', 'none')}",
            "data": {
                "source": resolved.get("overpass_source", "live"),
                "sources": resolved.get("candidate_sources", []),
                "count_returned": len(candidates_out),
                "fixture_notice": resolved.get("using_demo_data", False),
                "radius_m": resolved.get("pin", {}).get("radius_m") if resolved.get("pin") else None,
            },
        })

        result_status = resolved.get("status", "no_match")
        state.last_candidates = candidates_out
        state.last_constraints = constraints_out
        chosen = resolved.get("chosen_candidate") or {}
        resolved_pin = None
        if resolved.get("pin"):
            resolved_pin = {
                **resolved["pin"],
                "place_name": chosen.get("name"),
                "relation_phrase": resolved.get("relation_phrase", ""),
            }

        # A missed landmark can still be located from the caller's own GPS and
        # the relation they used.  This is deliberately independent of OSM
        # coordinates: the stored point is always our GPS-plus-offset estimate.
        fix = state.customer_gps
        unmapped = None
        if fix is not None and float(fix.get("acc", 9999.0)) <= _MARK_MAX_ACC_M:
            unmapped = _unmapped_landmark(parsed, resolved)

        if unmapped:
            marked, landmark_estimate = await _mark_unmapped(
                state, unmapped, heading_deg, fixture_flag, deadline, trace,
            )
            actions.extend(marked)
            result_status = "ok"
            pin_out, digipin_out, confidence_out = state.pin, state.digipin, state.confidence

        elif result_status == "ok" and resolved_pin:
            t_tr = time.perf_counter()
            guide = await _guide_to_resolved_pin(state, resolved_pin, text, fixture_flag, deadline, trace)
            tr_ms = round((time.perf_counter() - t_tr) * 1000, 1)
            trace.append({
                "step": "translation",
                "ms": tr_ms,
                "detail": f"{lang} -> {state.driver_lang}",
                "data": {"driver_instruction": guide.get("steps", [])[:1]},
            })

            pending = {
                "pin": resolved_pin,
                "digipin": resolved.get("digipin"),
                "confidence": resolved.get("confidence", 0.0),
                "candidates": candidates_out,
                "constraints": constraints_out,
                "guide": guide,
                "customer_phrase": text,
                "readback": resolved.get("readback", {}).get("text", ""),
            }
            pin_out = resolved_pin
            digipin_out = pending["digipin"]
            confidence_out = pending["confidence"]

            state.pin = resolved_pin
            state.digipin = pending["digipin"]
            state.confidence = pending["confidence"]
            state.pin_confirmed = True
            state.last_guidance = guide
            state.pending_resolution = None
            actions.append({
                "to": "customer",
                "kind": "show",
                "text": _CONFIRMED_TMPL.get(state.customer_lang, _CONFIRMED_TMPL["en"]),
                "lang": state.customer_lang,
                "payload": {
                    "pin": state.pin,
                    "digipin": state.digipin,
                    "confidence": state.confidence,
                    "candidates": candidates_out,
                    "constraints": constraints_out,
                },
            })
            notify_payload = _build_notify_payload(state, guide)
            trace.append({
                "step": "driver_payload",
                "ms": 0.0,
                "detail": "exact notify payload",
                "data": notify_payload,
            })
            actions.append({
                "to": "driver",
                "kind": "notify",
                "text": notify_payload["body"],
                "lang": state.driver_lang,
                "payload": notify_payload,
            })
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "confident pin confirmed and sent to driver",
                "data": {"status": result_status, "notify_sent": True},
            })

        elif result_status == "low_confidence":
            # Show the best guess to the customer as a provisional pin (with the
            # alternatives) so they can confirm, pick or drag it. It is not sent
            # to the driver until confirmed.
            state.pending_resolution = {
                "pin": resolved_pin,
                "digipin": resolved.get("digipin"),
                "confidence": resolved.get("confidence", 0.0),
                "candidates": candidates_out,
                "constraints": constraints_out,
                "guide": None,
                "customer_phrase": text,
                "readback": resolved.get("readback", {}).get("text", ""),
            } if resolved_pin else None
            state.awaiting_customer_location = True
            pin_out = resolved_pin
            digipin_out = resolved.get("digipin") if resolved_pin else None
            confidence_out = resolved.get("confidence", 0.0) if resolved_pin else 0.0
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": _ASK_CUSTOMER_MAP_OR_OPTIONS.get(
                    state.customer_lang, _ASK_CUSTOMER_MAP_OR_OPTIONS["en"]
                ),
                "lang": state.customer_lang,
                "payload": {
                    "map_fallback": True,
                    "gps": gps,
                    "candidates": candidates_out,
                    "provisional_pin": resolved_pin,
                    "alternatives": resolved.get("alternatives", []),
                    "confirm_or_correct": bool(resolved_pin),
                },
            })
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "low-confidence landmark withheld; ask customer to choose map point or real option",
                "data": {"status": result_status, "notify_sent": False},
            })

        elif result_status == "ambiguous":
            state.pending_resolution = None
            state.awaiting_customer_location = True
            question = resolved.get("question", {})
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": question.get("text", ""),
                "lang": state.customer_lang,
                "payload": {
                    "question": question,
                    "candidates": candidates_out,
                    "gps": gps,
                    "map_fallback": True,
                    "confirm_or_correct": True,
                },
            })
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "ask customer to choose a nearby match",
                "data": {"notify_sent": False},
            })

        elif result_status == "teach":
            if resolved_pin and parsed:
                resolved_pin["place_name"] = parsed[0].get("text")
                resolved_pin["relation_phrase"] = "your live location"
            ask_text = _TEACH_ASK.get(state.customer_lang, _TEACH_ASK["en"])
            resolved["readback"] = {"text": ask_text, "lang": state.customer_lang}
            state.awaiting_customer_location = False
            state.pending_resolution = {
                "pin": resolved_pin,
                "digipin": resolved.get("digipin"),
                "confidence": 0.0,
                "candidates": candidates_out,
                "constraints": constraints_out,
                "guide": None,
                "customer_phrase": text,
                "teaching": True,
                "readback": resolved.get("readback", {}).get("text", ""),
            }
            pin_out = resolved_pin
            digipin_out = resolved.get("digipin")
            confidence_out = 0.0
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": resolved.get("readback", {}).get("text", ""),
                "lang": state.customer_lang,
                "payload": {
                    "pin": resolved_pin,
                    "digipin": resolved.get("digipin"),
                    "teach": True,
                    "candidates": candidates_out,
                    "constraints": constraints_out,
                },
            })
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "ask customer to name this place",
                "data": {"notify_sent": False},
            })

        else:
            state.awaiting_customer_location = True
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": _ASK_CUSTOMER_MAP_OR_OPTIONS.get(
                    state.customer_lang, _ASK_CUSTOMER_MAP_OR_OPTIONS["en"]
                ),
                "lang": state.customer_lang,
                "payload": {
                    "map_fallback": True,
                    "gps": gps,
                    "candidates": candidates_out,
                },
            })
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "ask customer for map point or another nearby match",
                "data": {"notify_sent": False},
            })

    elif intent == "ASK_LOCATION":
        t_tr = time.perf_counter()
        if not state.pin_confirmed and not state.pending_resolution and _home_is_plausible(state):
            home = _home_resolution(state)
            state.pin = {**home["pin"], "place_name": "Saved door", "relation_phrase": home["relation_phrase"]}
            state.digipin = home["digipin"]
            state.confidence = home["confidence"]
            state.pin_confirmed = True
            state.last_candidates = home["candidates"]
            state.last_constraints = []
            state.last_guidance = None
            trace.append({"step": "home_pin", "ms": 0.0, "detail": "caller's saved door sent to driver"})
        if state.pin and state.pin_confirmed:
            guide = state.last_guidance
            if not guide:
                guide = await _guide_to_resolved_pin(
                    state, state.pin, state.customer_phrase, fixture_flag,
                    deadline, trace,
                )
                state.last_guidance = guide
            notify_payload = _build_notify_payload(state, guide)
            trace.append({
                "step": "translation",
                "ms": round((time.perf_counter() - t_tr) * 1000, 1),
                "detail": f"state -> {state.driver_lang}",
            })
            trace.append({
                "step": "driver_payload",
                "ms": 0.0,
                "detail": "exact notify payload from confirmed call-state pin",
                "data": notify_payload,
            })
            actions.append({
                "to": "driver",
                "kind": "notify",
                "text": notify_payload["body"],
                "lang": state.driver_lang,
                "payload": notify_payload,
            })
            candidates_out = state.last_candidates
            constraints_out = state.last_constraints
            pin_out = state.pin
            digipin_out = state.digipin
            confidence_out = state.confidence
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "notify driver (confirmed resolved pin)",
            })
        elif state.pending_resolution:
            pending = state.pending_resolution
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": pending.get("readback") or _ASK_CUSTOMER_WHERE.get(state.customer_lang, _ASK_CUSTOMER_WHERE["en"]),
                "lang": state.customer_lang,
                "payload": {
                    "pin": pending.get("pin"),
                    "digipin": pending.get("digipin"),
                    "confidence": pending.get("confidence", 0.0),
                    "candidates": pending.get("candidates", []),
                    "confirm_or_correct": True,
                },
            })
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "confirm pending customer pin",
                "data": {"notify_sent": False},
            })
        else:
            state.awaiting_customer_location = True
            reply = _ASK_CUSTOMER_WHERE.get(state.customer_lang, _ASK_CUSTOMER_WHERE["en"])
            asking_msg = _ASKING_CUSTOMER_DRIVER_MSG.get(state.driver_lang, _ASKING_CUSTOMER_DRIVER_MSG["en"])
            trace.append({
                "step": "translation",
                "ms": round((time.perf_counter() - t_tr) * 1000, 1),
                "detail": f"prompt -> {state.customer_lang}",
            })
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": reply,
                "lang": state.customer_lang,
                "payload": {},
            })
            actions.append({
                "to": "driver",
                "kind": "speak",
                "text": asking_msg,
                "lang": state.driver_lang,
                "payload": {"asking_customer": True},
            })
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "ask customer + notify driver",
                "data": {"awaiting_customer_location": True},
            })

    elif intent == "ASK_DISTANCE":
        t_g = time.perf_counter()
        if state.pin and state.pin_confirmed and state.driver_pos:
            dist = int(round(haversine(
                state.driver_pos["lat"], state.driver_pos["lng"],
                state.pin["lat"], state.pin["lng"],
            )))
            mins = max(1, round(dist / 250))
            reply = _DISTANCE_ETA_TMPL.get(state.driver_lang, _DISTANCE_ETA_TMPL["en"]).format(
                dist=dist, mins=mins,
            )
            trace.append({
                "step": "geometry",
                "ms": round((time.perf_counter() - t_g) * 1000, 1),
                "detail": f"{dist} m from the driver's current fix",
            })
            actions.append({
                "to": "driver",
                "kind": "speak",
                "text": reply,
                "lang": state.driver_lang,
                "payload": {"distance_m": dist, "eta_min": mins},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "distance from live driver fix"})
        elif state.pin and state.pin_confirmed:
            actions.append({
                "to": "driver",
                "kind": "speak",
                "text": _NO_DRIVER_POSITION.get(state.driver_lang, _NO_DRIVER_POSITION["en"]),
                "lang": state.driver_lang,
                "payload": {"distance_m": None, "eta_min": None},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "driver fix unavailable; no distance estimated"})
        else:
            state.awaiting_customer_location = True
            actions.append({
                "to": "driver",
                "kind": "speak",
                "text": _NO_PIN_FOR_DISTANCE.get(state.driver_lang, _NO_PIN_FOR_DISTANCE["en"]),
                "lang": state.driver_lang,
                "payload": {},
            })
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": _ASK_CUSTOMER_WHERE.get(state.customer_lang, _ASK_CUSTOMER_WHERE["en"]),
                "lang": state.customer_lang,
                "payload": {},
            })
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "no confirmed pin; request customer location",
                "data": {"awaiting_customer_location": True},
            })

    elif intent == "REPEAT":
        if state.last_guidance and state.last_guidance.get("steps"):
            step0 = state.last_guidance["steps"][0]
            alt_text = step0.get("alt_text") or step0.get("text", "")
            actions.append({
                "to": "driver",
                "kind": "speak",
                "text": alt_text,
                "lang": state.driver_lang,
                "payload": {"alt_landmark": step0.get("alt_landmark")},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "rephrased to driver"})
        else:
            state.awaiting_customer_location = True
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": _ASK_CUSTOMER_WHERE.get(state.customer_lang, _ASK_CUSTOMER_WHERE["en"]),
                "lang": state.customer_lang,
                "payload": {},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "ask customer"})

    elif intent == "CONFIRM":
        pending = state.pending_resolution
        if pending and pending.get("pin") and pending.get("digipin"):
            state.pin = pending["pin"]
            state.digipin = pending["digipin"]
            state.confidence = 0.9 if pending.get("teaching") else float(pending.get("confidence", 0.0))
            state.pin_confirmed = True
            state.last_guidance = pending.get("guide")
            if not state.last_guidance:
                state.last_guidance = await _guide_to_resolved_pin(
                    state, state.pin, pending.get("customer_phrase", state.customer_phrase), fixture_flag,
                    deadline, trace,
                )
            state.pending_resolution = None
            pin_out = state.pin
            digipin_out = state.digipin
            confidence_out = state.confidence
            await learn_from_confirmation(state)
            actions.append({
                "to": "customer",
                "kind": "show",
                "text": _CONFIRMED_TMPL.get(state.customer_lang, _CONFIRMED_TMPL["en"]),
                "lang": state.customer_lang,
                "payload": {
                    "pin": state.pin,
                    "digipin": state.digipin,
                    "confidence": state.confidence,
                    "confirmed": True,
                    "candidates": state.last_candidates,
                    "constraints": state.last_constraints,
                },
            })
            notify_payload = _build_notify_payload(state, state.last_guidance)
            trace.append({
                "step": "driver_payload",
                "ms": 0.0,
                "detail": "exact notify payload after customer confirmation",
                "data": notify_payload,
            })
            actions.append({
                "to": "driver",
                "kind": "notify",
                "text": notify_payload["body"],
                "lang": state.driver_lang,
                "payload": notify_payload,
            })
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "customer-confirmed pin sent to driver",
                "data": {"notify_sent": True},
            })
            result_status = "ok"
        elif state.pin and state.pin_confirmed:
            await learn_from_confirmation(state)
            actions.append({
                "to": "customer",
                "kind": "show",
                "text": _CONFIRMED_TMPL.get(state.customer_lang, _CONFIRMED_TMPL["en"]),
                "lang": state.customer_lang,
                "payload": {
                    "pin": state.pin,
                    "digipin": state.digipin,
                    "confidence": state.confidence,
                    "confirmed": True,
                    "candidates": state.last_candidates,
                    "constraints": state.last_constraints,
                },
            })
            pin_out = state.pin
            digipin_out = state.digipin
            confidence_out = state.confidence
            trace.append({"step": "delivery", "ms": 1.0, "detail": "confirmed existing call-state pin"})
        else:
            trace.append({
                "step": "delivery",
                "ms": 1.0,
                "detail": "no pending pin to confirm",
                "data": {"notify_sent": False},
            })

    elif intent == "DENY":
        pending = state.pending_resolution or {}
        estimate = state.landmark_estimates[-1] if state.landmark_estimates else None
        if estimate and estimate.get("id") is not None:
            try:
                await community.retract(int(estimate["id"]), _learner(state))
            except Exception as exc:
                logger.warning("Relation estimate retraction failed (%s)", type(exc).__name__)
            state.landmark_estimates = []
        state.pin = None
        state.pin_confirmed = False
        state.pending_resolution = None
        state.digipin = None
        state.confidence = 0.0
        state.last_guidance = None
        state.awaiting_customer_location = True
        correction_text = _DENY_ASK_WHICH.get(state.customer_lang, _DENY_ASK_WHICH["en"])
        actions.append({
            "to": "customer",
            "kind": "ask",
            "text": correction_text,
            "lang": state.customer_lang,
            "payload": {
                "candidates": state.last_candidates[:3],
                "correcting": True,
            },
        })
        trace.append({
            "step": "delivery",
            "ms": 1.0,
            "detail": "correction flow; old pin cleared",
            "data": {"notify_sent": False},
        })

    elif intent == "ARRIVED":
        if speaker == "driver" and state.driver_pos:
            outcome = await record_arrival(state, state.driver_pos["lat"], state.driver_pos["lng"])
            trace.append({"step": "learning", "ms": 0.0, "detail": outcome["reason"], "data": outcome})
        actions.append({
            "to": "customer",
            "kind": "ask",
            "text": _ARRIVED_ASK_CUSTOMER.get(state.customer_lang, _ARRIVED_ASK_CUSTOMER["en"]),
            "lang": state.customer_lang,
            "payload": {"arrived": True, "digipin": state.digipin},
        })
        trace.append({"step": "delivery", "ms": 1.0, "detail": "arrived prompt to customer"})

    elif intent == "GUIDE_CUSTOMER":
        # Stub – this feature is planned but not yet implemented
        stub_text = _GUIDE_CUSTOMER_STUB.get(state.customer_lang, _GUIDE_CUSTOMER_STUB["en"])
        actions.append({
            "to": "customer",
            "kind": "noop",
            "text": stub_text,
            "lang": state.customer_lang,
            "payload": {"stub": True},
        })
        trace.append({"step": "delivery", "ms": 0.0, "detail": "GUIDE_CUSTOMER stub"})

    else:  # OTHER
        result_status = "noop"
        trace.append({"step": "delivery", "ms": 0.0, "detail": "No action needed"})

    event_summary = {
        "ts": time.time(),
        "speaker": speaker,
        "lang": lang,
        "intent": intent,
        "status": result_status,
        "actions": [{"to": a["to"], "kind": a["kind"], "lang": a["lang"]} for a in actions],
    }
    state.events.append(event_summary)
    if len(state.events) > 200:
        del state.events[:-200]
    state.publish("pin" if intent == "LOCATE_CUSTOMER" else "utterance")
    total_ms = round((time.perf_counter() - turn_started) * 1000, 1)

    return {
        "call_id": state.call_id,
        "intent": intent,
        "entities": entities,
        "status": result_status,
        "pin": pin_out,
        "digipin": digipin_out,
        "confidence": confidence_out,
        "candidates": candidates_out,
        "constraints": constraints_out,
        "alternatives": alternatives_out,
        "guide_pending": state.guide_pending,
        "learned": state.learned[learned_before:],
        "landmark_estimate": landmark_estimate,
        "voice_guide": state.voice_guide is not None,
        "home_saved": state.home_pin is not None,
        "timings_ms": {
            "intent": intent_ms,
            "resolve": resolve_ms,
            "total": total_ms,
        },
        "actions": actions,
        "trace": trace,
        "using_demo_data": any(
            bool((entry.get("data") or {}).get("fixture_notice")) for entry in trace
        ),
    }


async def process_selected_pin(
    state: CallState,
    point: dict[str, float],
    place_name: Optional[str],
    use_fixture: bool,
    deadline: Optional[Deadline] = None,
    selected_source: Optional[str] = None,
) -> dict[str, Any]:
    """Accept an explicit customer map tap or a selected nearby OSM option."""
    learned_before = len(state.learned)
    started = time.perf_counter()
    lat, lng = float(point["lat"]), float(point["lng"])
    radius_m = max(10, min(100, int(round(float(point.get("acc", 25.0))))))
    digipin = format_digipin(encode_digipin(lat, lng))
    moved_landmark = None
    if selected_source == "drag":
        moved_landmark = await _move_to_corrected_spot(state, lat, lng)
        if state.landmark_estimates:
            # Correcting the spot must not rename the place the customer mentioned.
            place_name = state.landmark_estimates[-1]["name"]
    state.pin = {
        "lat": lat,
        "lng": lng,
        "radius_m": radius_m,
        "place_name": place_name,
        "relation_phrase": "customer-selected location",
    }
    state.digipin = digipin
    state.confidence = 0.9
    state.pin_confirmed = True
    state.awaiting_customer_location = False
    state.pending_resolution = None
    state.customer_phrase = place_name or "Customer selected a map point"
    state.last_parsed = []
    state.last_candidates = [{
        "name": place_name or "Customer selected map point",
        "lat": lat,
        "lng": lng,
        "score": 1.0,
        "source": "customer_selected",
        "chosen": True,
    }]
    state.last_constraints = []
    if selected_source == "drag":
        # The customer placed this point themselves, so it is safe to learn from it.
        try:
            learned = await community.observe(state.learn_landmarks, lat, lng, 10.0, "customer_drag", _learner(state))
            _record_learned(state, learned, None)
        except Exception as exc:
            logger.warning("Learning from dragged pin failed (%s)", type(exc).__name__)

    trace: list[dict[str, Any]] = [{
        "step": "customer_selection",
        "ms": round((time.perf_counter() - started) * 1000, 1),
        "detail": "customer selected a map point or nearby map result",
        "data": {
            "source": "customer_selected",
            "place_name": place_name,
            "accuracy_m": radius_m,
        },
    }]
    guide_started = time.perf_counter()
    guide = await _guide_to_resolved_pin(
        state, state.pin, state.customer_phrase, use_fixture, deadline, trace,
    )
    state.last_guidance = guide
    trace.append({
        "step": "translation",
        "ms": round((time.perf_counter() - guide_started) * 1000, 1),
        "detail": f"customer selection -> {state.driver_lang}",
    })
    payload = _build_notify_payload(state, guide)
    trace.append({
        "step": "driver_payload",
        "ms": 0.0,
        "detail": "customer-selected location sent to driver",
        "data": payload,
    })
    actions = [
        {
            "to": "customer",
            "kind": "show",
            "text": _CONFIRMED_TMPL.get(state.customer_lang, _CONFIRMED_TMPL["en"]),
            "lang": state.customer_lang,
            "payload": {
                "pin": state.pin,
                "digipin": state.digipin,
                "confidence": state.confidence,
                "confirmed": True,
                "candidates": state.last_candidates,
            },
        },
        {
            "to": "driver",
            "kind": "notify",
            "text": payload["body"],
            "lang": state.driver_lang,
            "payload": payload,
        },
    ]
    trace.append({
        "step": "delivery",
        "ms": 1.0,
        "detail": "customer-selected location confirmed and sent",
        "data": {"status": "ok", "notify_sent": True},
    })
    state.touch()
    state.events.append({
        "ts": time.time(),
        "speaker": "customer",
        "lang": state.customer_lang,
        "intent": "LOCATE_CUSTOMER",
        "status": "ok",
        "actions": [{"to": action["to"], "kind": action["kind"], "lang": action["lang"]} for action in actions],
    })
    state.publish("pin")
    return {
        "call_id": state.call_id,
        "intent": "LOCATE_CUSTOMER",
        "entities": {"manual_selection": True},
        "status": "ok",
        "pin": state.pin,
        "digipin": state.digipin,
        "confidence": state.confidence,
        "candidates": state.last_candidates,
        "constraints": [],
        "alternatives": [],
        "guide_pending": state.guide_pending,
        "learned": state.learned[learned_before:],
        "landmark_estimate": moved_landmark,
        "voice_guide": state.voice_guide is not None,
        "home_saved": state.home_pin is not None,
        "timings_ms": {"total": round((time.perf_counter() - started) * 1000, 1)},
        "actions": actions,
        "trace": trace,
        "using_demo_data": bool(use_fixture),
    }


async def confirm_call_memory(state: CallState) -> int:
    """Persist aliases for a call when customer opts in."""
    if not state.pin or not state.digipin:
        return 0
    saved = 0
    for lm in state.last_parsed:
        await upsert_alias(
            alias_raw=lm["text"],
            lang=state.customer_lang,
            digipin=state.digipin,
            lat=state.pin["lat"],
            lng=state.pin["lng"],
        )
        saved += 1
    return saved
