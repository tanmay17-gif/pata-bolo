"""
Pata Bolo – The Call Layer (mediation between Customer and Driver).

Rule-based intent classifier first (from lexicon.json), with optional LLM
intent fallback ONLY when rules return OTHER (strict Pydantic schema, 4 s timeout).
Reuses parser, resolver, guidance, memory, readback, and template-based translation.
"""
from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Literal, Optional

import httpx
from pydantic import BaseModel, ValidationError

from backend.app.call_state import CallState
from backend.app.config import settings
from backend.app.geo import haversine
from backend.app.guidance import get_guidance
from backend.app.memory import upsert_alias
from backend.app.parser import parse_transcript
from backend.app.readback import build_readback
from backend.app.resolver import resolve_location

logger = logging.getLogger(__name__)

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

_GUIDE_CUSTOMER_STUB = {
    "hi": "यह सुविधा अभी उपलब्ध नहीं है।",
    "en": "This feature is not available yet.",
    "mr": "ही सुविधा अद्याप उपलब्ध नाही.",
    "ta": "இந்த வசதி இன்னும் கிடைக்கவில்லை.",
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


def classify_intent_rules(text: str, lang: str, speaker: str = "customer") -> tuple[IntentName, dict[str, Any]]:
    """
    Rule-based intent classification across hi/Hinglish, en, mr, ta.
    """
    norm = _norm(text)
    if not norm:
        return "OTHER", {}

    # Search active language first, then other languages (handles Hinglish/code-switching)
    ordered_langs = [lang] + [l for l in ("hi", "en", "mr", "ta") if l != lang]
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


async def process_utterance(
    state: CallState,
    speaker: Literal["customer", "driver"],
    text: str,
    lang: str,
    gps: Optional[dict[str, float]] = None,
    driver_pos: Optional[dict[str, float]] = None,
    use_fixture: Optional[bool] = None,
) -> dict[str, Any]:
    """
    Process a single utterance in a simulated call and return intent, entities,
    status, actions, and step-by-step trace timings.
    """
    state.touch()
    if driver_pos:
        state.driver_pos = driver_pos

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
        "data": {
            "fix": {"lat": gps.get("lat"), "lng": gps.get("lng")} if gps else None,
            "accuracy_m": gps.get("acc") if gps else None,
        },
    })

    # Step 1: Intent classification
    t0 = time.perf_counter()
    intent, entities = classify_intent_rules(text, lang, speaker=speaker)
    used_llm = False
    if intent == "OTHER" and settings.has_llm:
        llm_intent, llm_entities = await _llm_classify_intent(text, lang, speaker)
        if llm_intent != "OTHER":
            intent, entities = llm_intent, llm_entities
            used_llm = True
    intent_ms = round((time.perf_counter() - t0) * 1000, 1)
    trace.append({
        "step": "intent",
        "ms": intent_ms,
        "detail": f"{intent} ({'llm' if used_llm else 'rules'})",
        "data": {"intent": intent, "classifier": "llm" if used_llm else "rules", "entities": entities},
    })

    result_status = "ok"
    pin_out = state.pin
    digipin_out = state.digipin
    confidence_out = state.confidence
    candidates_out: list[dict[str, Any]] = []
    constraints_out: list[dict[str, Any]] = []

    if intent == "LOCATE_CUSTOMER":
        t_lm = time.perf_counter()
        parsed = entities.get("landmarks") or parse_transcript(text, lang)
        lm_ms = round((time.perf_counter() - t_lm) * 1000, 1)
        trace.append({
            "step": "landmarks",
            "ms": lm_ms,
            "detail": ", ".join(p["text"] for p in parsed) if parsed else "none",
            "data": {
                "landmarks": [
                    {"text": p.get("text"), "relation": p.get("relation"), "category": p.get("category")}
                    for p in parsed
                ],
            },
        })

        t_res = time.perf_counter()
        resolved = await resolve_location(
            parsed=parsed,
            gps=gps,
            lang=lang,
            whisper=False,
            area_hint=None,
            use_fixture=fixture_flag,
            trace=trace,
        )
        res_ms = round((time.perf_counter() - t_res) * 1000, 1)

        candidates_out = resolved.get("candidates", [])
        constraints_out = resolved.get("constraints", [])
        trace.append({
            "step": "candidates",
            "ms": round(res_ms * 0.6, 1),
            "detail": f"{len(candidates_out)} match(es) ({resolved.get('overpass_source', 'live')})",
            "data": {
                "source": resolved.get("overpass_source", "live"),
                "count_returned": len(candidates_out),
                "fixture_notice": resolved.get("overpass_source") == "fixture" and not fixture_flag,
                "candidates": candidates_out,
            },
        })
        trace.append({
            "step": "geometry",
            "ms": round(res_ms * 0.4, 1),
            "detail": f"radius {resolved['pin']['radius_m']} m" if resolved.get("pin") else resolved.get("status", "none"),
        })

        result_status = resolved.get("status", "no_match")
        state.customer_phrase = text
        state.last_parsed = parsed
        state.last_candidates = candidates_out
        state.last_constraints = constraints_out

        if result_status in ("ok", "low_confidence") and resolved.get("pin"):
            chosen = resolved.get("chosen_candidate") or {}
            resolved_pin = {
                **resolved["pin"],
                "place_name": chosen.get("name"),
                "relation_phrase": resolved.get("relation_phrase", ""),
            }
            state.pin = resolved_pin
            state.digipin = resolved.get("digipin")
            state.confidence = resolved.get("confidence", 0.0)
            pin_out = state.pin
            digipin_out = state.digipin
            confidence_out = state.confidence

            # Build guidance in driver's language
            t_tr = time.perf_counter()
            d_pos = state.driver_pos or {
                "lat": state.pin["lat"] - 0.003,
                "lng": state.pin["lng"] - 0.003,
            }
            guide = await get_guidance(
                from_lat=d_pos["lat"],
                from_lng=d_pos["lng"],
                to_lat=state.pin["lat"],
                to_lng=state.pin["lng"],
                lang=state.driver_lang,
                customer_phrase=text,
                use_fixture=fixture_flag,
            )
            state.last_guidance = guide
            first_step = guide["steps"][0]["text"] if guide.get("steps") else ""
            tr_ms = round((time.perf_counter() - t_tr) * 1000, 1)
            trace.append({
                "step": "translation",
                "ms": tr_ms,
                "detail": f"{lang} -> {state.driver_lang}",
            })

            if result_status == "low_confidence":
                rb_text = resolved.get("readback", {}).get("text", "")
                actions.append({
                    "to": "customer",
                    "kind": "ask",
                    "text": rb_text,
                    "lang": state.customer_lang,
                    "payload": {"pin": state.pin, "digipin": state.digipin, "confidence": state.confidence},
                })
            else:
                state.pin_confirmed = True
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
                # Compute driver distance if driver_pos available
                dist_m: Optional[int] = None
                if state.driver_pos and state.pin:
                    dist_m = int(haversine(
                        state.driver_pos["lat"], state.driver_pos["lng"],
                        state.pin["lat"], state.pin["lng"],
                    ))
                notify_title = _NOTIFY_LOCATION_TITLE.get(
                    state.driver_lang, _NOTIFY_LOCATION_TITLE["en"]
                ).format(customer_name=state.customer_name)
                notify_payload = {
                    "title": notify_title,
                    "body": first_step,
                    "distance_m": dist_m,
                    "lat": state.pin["lat"],
                    "lng": state.pin["lng"],
                    "radius_m": state.pin["radius_m"],
                    "digipin": state.digipin,
                    "confidence": state.confidence,
                    "place_name": state.pin.get("place_name"),
                    "relation_phrase": state.pin.get("relation_phrase"),
                    "candidates": candidates_out,
                    "constraints": constraints_out,
                    "link": f"/d/{state.digipin}",
                    "guide": guide,
                }
                trace.append({
                    "step": "driver_payload",
                    "ms": 0.0,
                    "detail": "exact notify payload",
                    "data": notify_payload,
                })
                actions.append({
                    "to": "driver",
                    "kind": "notify",
                    "text": first_step,
                    "lang": state.driver_lang,
                    "payload": notify_payload,
                })
            trace.append({"step": "delivery", "ms": 1.0, "detail": f"to {actions[-1]['to']}"})

        elif result_status == "ambiguous":
            q = resolved.get("question", {})
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": q.get("text", ""),
                "lang": state.customer_lang,
                "payload": {"question": q, "candidates": candidates_out},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "ask customer (disambiguate)"})

        elif result_status == "teach":
            state.pin = resolved.get("pin")
            state.digipin = resolved.get("digipin")
            pin_out = state.pin
            digipin_out = state.digipin
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": resolved.get("readback", {}).get("text", ""),
                "lang": state.customer_lang,
                "payload": {"pin": state.pin, "digipin": state.digipin, "teach": True},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "ask customer (teach)"})

        else:
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": resolved.get("readback", {}).get("text", ""),
                "lang": state.customer_lang,
                "payload": {},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "ask customer (no match)"})

    elif intent == "ASK_LOCATION":
        t_tr = time.perf_counter()
        if state.pin and state.pin_confirmed:
            # Pin is confirmed – re-send notify to driver directly
            dist_m_ask: Optional[int] = None
            if state.driver_pos and state.pin:
                dist_m_ask = int(haversine(
                    state.driver_pos["lat"], state.driver_pos["lng"],
                    state.pin["lat"], state.pin["lng"],
                ))
            first_step_ask = ""
            if state.last_guidance and state.last_guidance.get("steps"):
                first_step_ask = state.last_guidance["steps"][0]["text"]
            notify_title_ask = _NOTIFY_LOCATION_TITLE.get(
                state.driver_lang, _NOTIFY_LOCATION_TITLE["en"]
            ).format(customer_name=state.customer_name)
            trace.append({"step": "translation", "ms": round((time.perf_counter() - t_tr) * 1000, 1), "detail": f"state -> {state.driver_lang}"})
            notify_payload = {
                "title": notify_title_ask,
                "body": first_step_ask,
                "distance_m": dist_m_ask,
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
                "guide": state.last_guidance,
            }
            trace.append({"step": "driver_payload", "ms": 0.0, "detail": "exact notify payload", "data": notify_payload})
            actions.append({
                "to": "driver",
                "kind": "notify",
                "text": first_step_ask,
                "lang": state.driver_lang,
                "payload": notify_payload,
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "notify driver (existing pin)"})
        elif state.pin:
            # Pin exists but not yet confirmed – ask customer to confirm
            lm_summary = _format_structured_landmark_summary(state.last_parsed, state.driver_lang)
            cue = ""
            if state.last_guidance and state.last_guidance.get("steps"):
                cue = state.last_guidance["steps"][0]["text"]
            reply = _DRIVER_LOCATION_PREFIX.get(state.driver_lang, _DRIVER_LOCATION_PREFIX["en"]).format(
                landmark=lm_summary or state.customer_phrase or state.digipin,
                cue=cue,
            ).strip()
            trace.append({"step": "translation", "ms": round((time.perf_counter() - t_tr) * 1000, 1), "detail": f"state -> {state.driver_lang}"})
            actions.append({
                "to": "driver",
                "kind": "speak",
                "text": reply,
                "lang": state.driver_lang,
                "payload": {"pin": state.pin, "digipin": state.digipin, "guide": state.last_guidance},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "to driver"})
        else:
            # No pin yet – ask customer where they are; tell driver we're asking
            reply = _ASK_CUSTOMER_WHERE.get(state.customer_lang, _ASK_CUSTOMER_WHERE["en"])
            asking_msg = _ASKING_CUSTOMER_DRIVER_MSG.get(state.driver_lang, _ASKING_CUSTOMER_DRIVER_MSG["en"])
            trace.append({"step": "translation", "ms": round((time.perf_counter() - t_tr) * 1000, 1), "detail": f"prompt -> {state.customer_lang}"})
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
            trace.append({"step": "delivery", "ms": 1.0, "detail": "ask customer + notify driver"})

    elif intent == "ASK_DISTANCE":
        t_g = time.perf_counter()
        if state.pin:
            d_pos = state.driver_pos or {
                "lat": state.pin["lat"] - 0.003,
                "lng": state.pin["lng"] - 0.003,
            }
            dist = int(round(haversine(d_pos["lat"], d_pos["lng"], state.pin["lat"], state.pin["lng"])))
            mins = max(1, round(dist / 250))  # ~15 km/h urban last-mile speed
            reply = _DISTANCE_ETA_TMPL.get(state.driver_lang, _DISTANCE_ETA_TMPL["en"]).format(
                dist=dist, mins=mins
            )
            trace.append({"step": "geometry", "ms": round((time.perf_counter() - t_g) * 1000, 1), "detail": f"{dist} m"})
            actions.append({
                "to": "driver",
                "kind": "speak",
                "text": reply,
                "lang": state.driver_lang,
                "payload": {"distance_m": dist, "eta_min": mins},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "to driver"})
        else:
            reply = _NO_PIN_FOR_DISTANCE.get(state.driver_lang, _NO_PIN_FOR_DISTANCE["en"])
            actions.append({
                "to": "driver",
                "kind": "speak",
                "text": reply,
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
            trace.append({"step": "delivery", "ms": 1.0, "detail": "no pin yet"})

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
            actions.append({
                "to": "customer",
                "kind": "ask",
                "text": _ASK_CUSTOMER_WHERE.get(state.customer_lang, _ASK_CUSTOMER_WHERE["en"]),
                "lang": state.customer_lang,
                "payload": {},
            })
            trace.append({"step": "delivery", "ms": 1.0, "detail": "ask customer"})

    elif intent == "CONFIRM":
        if state.pin and state.digipin:
            actions.append({
                "to": "customer",
                "kind": "show",
                "text": _CONFIRMED_TMPL.get(state.customer_lang, _CONFIRMED_TMPL["en"]),
                "lang": state.customer_lang,
                "payload": {"pin": state.pin, "digipin": state.digipin, "confirmed": True},
            })
            if state.last_guidance and state.last_guidance.get("steps"):
                actions.append({
                    "to": "driver",
                    "kind": "speak",
                    "text": state.last_guidance["steps"][0]["text"],
                    "lang": state.driver_lang,
                    "payload": {"pin": state.pin, "digipin": state.digipin, "guide": state.last_guidance},
                })
        trace.append({"step": "delivery", "ms": 1.0, "detail": "confirmed"})

    elif intent == "DENY":
        actions.append({
            "to": "customer",
            "kind": "ask",
            "text": _DENY_ASK_WHICH.get(state.customer_lang, _DENY_ASK_WHICH["en"]),
            "lang": state.customer_lang,
            "payload": {"candidates": state.last_candidates[:3], "correcting": True},
        })
        trace.append({"step": "delivery", "ms": 1.0, "detail": "correction flow"})

    elif intent == "ARRIVED":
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
        "actions": actions,
        "trace": trace,
        "using_demo_data": any(
            bool((entry.get("data") or {}).get("fixture_notice")) for entry in trace
        ),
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
