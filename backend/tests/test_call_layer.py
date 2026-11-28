"""
Tests for the Call Layer:
- Golden intent set (4+ phrases per intent across hi, en, mr, ta)
- Call state TTL (30 min expiry)
- Action mapping & step-by-step trace timings
- Optional LLM fallback ONLY when rules return OTHER
"""
from __future__ import annotations

import json
import time
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app.call_state import CALL_TTL_SECONDS, _calls, create_call, get_call, prune_expired
from backend.app.config import settings
from backend.app.layer import classify_intent_rules, process_utterance
from backend.app.main import app

GOLDEN_INTENTS = [
    # LOCATE_CUSTOMER (hi, en, mr, ta)
    ("Hari Sweets ke saamne hoon", "hi", "customer", "LOCATE_CUSTOMER"),
    ("In front of Axis Bank ATM", "en", "customer", "LOCATE_CUSTOMER"),
    ("शाळेच्या समोर उभा आहे", "mr", "customer", "LOCATE_CUSTOMER"),
    ("கோவிலுக்கு பக்கத்தில் இருக்கேன்", "ta", "customer", "LOCATE_CUSTOMER"),
    # ASK_LOCATION
    ("kahan ho bhaiya", "hi", "driver", "ASK_LOCATION"),
    ("Where are you right now", "en", "driver", "ASK_LOCATION"),
    ("कुठे आहात आपण", "mr", "driver", "ASK_LOCATION"),
    ("எங்க இருக்கீங்க", "ta", "driver", "ASK_LOCATION"),
    # ASK_DISTANCE
    ("kitna door hai abhi", "hi", "driver", "ASK_DISTANCE"),
    ("how far is the pin", "en", "driver", "ASK_DISTANCE"),
    ("किती लांब आहे", "mr", "driver", "ASK_DISTANCE"),
    ("எவ்வளவு தூரம் இருக்கு", "ta", "driver", "ASK_DISTANCE"),
    # REPEAT
    ("phir se bolo", "hi", "driver", "REPEAT"),
    ("please repeat that", "en", "driver", "REPEAT"),
    ("पुन्हा सांगा", "mr", "driver", "REPEAT"),
    ("திரும்ப சொல்லுங்க", "ta", "driver", "REPEAT"),
    # CONFIRM
    ("haan sahi hai", "hi", "customer", "CONFIRM"),
    ("yes correct", "en", "customer", "CONFIRM"),
    ("हो बरोबर आहे", "mr", "customer", "CONFIRM"),
    ("ஆமா சரி", "ta", "customer", "CONFIRM"),
    # DENY
    ("nahi galat hai", "hi", "customer", "DENY"),
    ("no wrong place", "en", "customer", "DENY"),
    ("नाही चूक आहे", "mr", "customer", "DENY"),
    ("இல்லை தவறு", "ta", "customer", "DENY"),
    # ARRIVED
    ("main pahunch gaya", "hi", "driver", "ARRIVED"),
    ("I have arrived", "en", "driver", "ARRIVED"),
    ("मी पोहोचलो", "mr", "driver", "ARRIVED"),
    ("வந்துட்டேன்", "ta", "driver", "ARRIVED"),
    # OTHER
    ("hello", "en", "customer", "OTHER"),
    ("namaste", "hi", "customer", "OTHER"),
    ("नमस्कार", "mr", "customer", "OTHER"),
    ("வணக்கம்", "ta", "customer", "OTHER"),
]


@pytest.mark.parametrize("text,lang,speaker,expected", GOLDEN_INTENTS)
def test_golden_intent_classification(text, lang, speaker, expected):
    intent, _ = classify_intent_rules(text, lang, speaker=speaker)
    assert intent == expected, f"Expected {expected} for {text!r} ({lang}), got {intent}"


def test_call_state_ttl():
    _calls.clear()
    st = create_call("hi", "ta")
    assert get_call(st.call_id) is not None

    # Simulate expiry after 30 minutes
    st.updated_at = time.time() - (CALL_TTL_SECONDS + 5)
    assert get_call(st.call_id) is None
    assert prune_expired() == 0  # already pruned by get_call


@pytest.mark.asyncio
async def test_call_layer_actions_and_trace(monkeypatch):
    monkeypatch.setattr(settings, "demo_fixture", "1")
    _calls.clear()
    st = create_call(customer_lang="hi", driver_lang="ta")

    # 1. Driver asks before pin -> asks customer
    r0 = await process_utterance(st, "driver", "எங்க இருக்கீங்க", "ta", use_fixture=True)
    assert r0["intent"] == "ASK_LOCATION"
    assert r0["actions"][0]["to"] == "customer"
    assert r0["actions"][0]["kind"] == "ask"
    assert any(t["step"] == "intent" and isinstance(t["ms"], float) for t in r0["trace"])

    # 2. Customer locates -> sends pin to customer + Tamil instruction to driver
    r1 = await process_utterance(
        st,
        "customer",
        "Hari Sweets ke saamne hoon, neele mandir ke peeche",
        "hi",
        gps={"lat": 19.0760, "lng": 72.8777, "acc": 20.0},
        driver_pos={"lat": 19.0732, "lng": 72.8750},
        use_fixture=True,
    )
    assert r1["intent"] == "LOCATE_CUSTOMER"
    assert r1["status"] == "ok"
    assert r1["digipin"] is not None
    assert any(a["to"] == "driver" and a["lang"] == "ta" and a["kind"] in ("speak", "notify") for a in r1["actions"])
    steps = {t["step"] for t in r1["trace"]}
    assert {"intent", "landmarks", "candidates", "geometry", "translation", "delivery"}.issubset(steps)

    # 3. Driver asks distance -> computes metres and speaks in Tamil
    r2 = await process_utterance(st, "driver", "எவ்வளவு தூரம்", "ta", use_fixture=True)
    assert r2["intent"] == "ASK_DISTANCE"
    assert r2["actions"][0]["to"] == "driver"
    assert r2["actions"][0]["payload"]["distance_m"] > 0

    # 4. Driver asks repeat -> alternate landmark in Tamil
    r3 = await process_utterance(st, "driver", "திரும்ப சொல்லுங்க", "ta", use_fixture=True)
    assert r3["intent"] == "REPEAT"
    assert r3["actions"][0]["to"] == "driver"

    # 5. Driver arrives -> asks customer to confirm
    r4 = await process_utterance(st, "driver", "வந்துட்டேன்", "ta", use_fixture=True)
    assert r4["intent"] == "ARRIVED"
    assert r4["actions"][0]["to"] == "customer"
    assert r4["actions"][0]["payload"]["arrived"] is True

    # 6. Small talk -> OTHER -> no actions
    r5 = await process_utterance(st, "customer", "namaste", "hi", use_fixture=True)
    assert r5["intent"] == "OTHER"
    assert r5["status"] == "noop"
    assert r5["actions"] == []


@pytest.mark.asyncio
async def test_llm_fallback_only_on_other(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "fake-key")
    monkeypatch.setattr(settings, "demo_fixture", "1")
    st = create_call("hi", "en")

    with patch("backend.app.layer._llm_classify_intent", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = ("ASK_DISTANCE", {})
        # Rule matches ARRIVED -> LLM must NOT be called
        await process_utterance(st, "driver", "arrived", "en", use_fixture=True)
        assert not mock_llm.called

        # Small talk -> rules return OTHER -> LLM IS called
        r = await process_utterance(st, "driver", "how much longer buddy", "en", use_fixture=True)
        assert mock_llm.called
        assert r["intent"] == "ASK_DISTANCE"


def test_call_http_endpoints(monkeypatch):
    monkeypatch.setattr(settings, "demo_fixture", "1")
    with TestClient(app) as client:
        c_resp = client.post("/api/call", json={"customer_lang": "hi", "driver_lang": "en"})
        assert c_resp.status_code == 200
        call_id = c_resp.json()["call_id"]

        u_resp = client.post(
            f"/api/call/{call_id}/utterance",
            json={
                "speaker": "customer",
                "text": "Hari Sweets ke saamne hoon",
                "lang": "hi",
                "gps": {"lat": 19.0760, "lng": 72.8777, "acc": 20.0},
            },
        )
        assert u_resp.status_code == 200
        data = u_resp.json()
        assert data["intent"] == "LOCATE_CUSTOMER"
        assert data["digipin"] is not None

        g_resp = client.get(f"/api/call/{call_id}")
        assert g_resp.status_code == 200
        assert g_resp.json()["digipin"] == data["digipin"]


# ── New notify-flow tests ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_ask_location_no_pin_yields_ask_no_notify(monkeypatch):
    """ASK_LOCATION with no pin → ask to customer + status msg to driver; NO notify action."""
    monkeypatch.setattr(settings, "demo_fixture", "1")
    _calls.clear()
    st = create_call(customer_lang="hi", driver_lang="en")

    r = await process_utterance(st, "driver", "kahan ho bhaiya", "hi", use_fixture=True)
    assert r["intent"] == "ASK_LOCATION"
    # Must ask the customer
    customer_actions = [a for a in r["actions"] if a["to"] == "customer"]
    assert any(a["kind"] == "ask" for a in customer_actions), "Should ask customer when no pin"
    # Must NOT send notify to driver
    notify_actions = [a for a in r["actions"] if a["kind"] == "notify"]
    assert len(notify_actions) == 0, "No notify without a confirmed pin"


@pytest.mark.asyncio
async def test_ask_location_existing_confirmed_pin_yields_notify(monkeypatch):
    """ASK_LOCATION with an existing green-confidence confirmed pin → notify to driver."""
    monkeypatch.setattr(settings, "demo_fixture", "1")
    _calls.clear()
    st = create_call(customer_lang="hi", driver_lang="en")

    # First: customer locates (green confidence via fixture)
    r0 = await process_utterance(
        st,
        "customer",
        "Hari Sweets ke saamne hoon, neele mandir ke peeche",
        "hi",
        gps={"lat": 19.0760, "lng": 72.8777, "acc": 20.0},
        driver_pos={"lat": 19.0732, "lng": 72.8750},
        use_fixture=True,
    )
    assert r0["status"] == "ok"
    assert st.pin_confirmed is True

    # Now driver asks ASK_LOCATION → should re-send notify
    r1 = await process_utterance(st, "driver", "kahan ho bhaiya", "hi", use_fixture=True)
    assert r1["intent"] == "ASK_LOCATION"
    notify_actions = [a for a in r1["actions"] if a["kind"] == "notify" and a["to"] == "driver"]
    assert len(notify_actions) == 1, "Should re-send notify to driver with existing confirmed pin"
    payload = notify_actions[0]["payload"]
    assert payload.get("lat") == st.pin["lat"]
    assert payload.get("digipin") == st.digipin


@pytest.mark.asyncio
async def test_locate_customer_green_confidence_notify_to_driver_only(monkeypatch):
    """LOCATE_CUSTOMER with green confidence → notify to driver only; customer gets show."""
    monkeypatch.setattr(settings, "demo_fixture", "1")
    _calls.clear()
    st = create_call(customer_lang="hi", driver_lang="ta")

    r = await process_utterance(
        st,
        "customer",
        "Hari Sweets ke saamne hoon, neele mandir ke peeche",
        "hi",
        gps={"lat": 19.0760, "lng": 72.8777, "acc": 20.0},
        driver_pos={"lat": 19.0732, "lng": 72.8750},
        use_fixture=True,
    )
    assert r["status"] == "ok"
    assert r["digipin"] is not None

    # Driver must get notify (not speak)
    driver_actions = [a for a in r["actions"] if a["to"] == "driver"]
    assert len(driver_actions) == 1
    assert driver_actions[0]["kind"] == "notify", f"Expected notify, got {driver_actions[0]['kind']}"
    assert driver_actions[0]["payload"].get("title"), "notify must have a title"

    # Customer must get show (not notify)
    customer_actions = [a for a in r["actions"] if a["to"] == "customer"]
    assert len(customer_actions) == 1
    assert customer_actions[0]["kind"] == "show"
    # Confirm pin_confirmed is set
    assert st.pin_confirmed is True


@pytest.mark.asyncio
async def test_locate_customer_low_confidence_no_notify(monkeypatch):
    """LOCATE_CUSTOMER with low-confidence result → ask customer; NO notify to driver."""
    monkeypatch.setattr(settings, "demo_fixture", "1")
    _calls.clear()
    st = create_call(customer_lang="hi", driver_lang="en")

    # Patch resolve_location to return low_confidence
    async def _mock_resolve(**kwargs):
        return {
            "status": "low_confidence",
            "pin": {"lat": 19.076, "lng": 72.877, "radius_m": 200},
            "digipin": "TEST1234",
            "confidence": 0.3,
            "candidates": [],
            "constraints": [],
            "readback": {"text": "Is this near Hari Sweets?", "lang": "hi"},
        }

    with patch("backend.app.layer.resolve_location", new=_mock_resolve):
        r = await process_utterance(
            st,
            "customer",
            "Hari Sweets ke saamne hoon",
            "hi",
            gps={"lat": 19.0760, "lng": 72.8777, "acc": 20.0},
            use_fixture=True,
        )

    assert r["status"] == "low_confidence"
    notify_actions = [a for a in r["actions"] if a["kind"] == "notify"]
    assert len(notify_actions) == 0, "Low-confidence pin must NOT trigger notify"
    # Customer should get ask
    ask_actions = [a for a in r["actions"] if a["to"] == "customer" and a["kind"] == "ask"]
    assert len(ask_actions) == 1
    assert st.pin_confirmed is False


@pytest.mark.asyncio
async def test_axis_bank_phrase_selects_nearest_customer_branch(monkeypatch):
    """The trace should expose when a nearby brand-tagged branch is omitted."""
    monkeypatch.setattr(settings, "demo_fixture", "")
    _calls.clear()
    st = create_call(customer_lang="hi", driver_lang="en")

    gps = {"lat": 12.0, "lng": 77.0, "acc": 15.0}
    nearest_brand_only = {
        "type": "node",
        "lat": 12.00005,
        "lon": 77.0,
        "tags": {"brand": "Axis Bank", "amenity": "bank", "addr:street": "North Road"},
    }
    farther_named_branch = {
        "type": "node",
        "lat": 12.005,
        "lon": 77.0,
        "tags": {"name": "Axis Bank", "amenity": "bank", "addr:street": "South Road"},
    }

    async def fake_fetch_candidates(lat, lng, radius, name_query, category_tags, use_fixture=False, trace=None, deadline=None):
        if trace is not None:
            trace.append({
                "step": "query",
                "ms": 0.0,
                "detail": "mocked live Overpass results",
                "data": {
                    "service": "overpass",
                    "radius_m": radius,
                    "filters": {"name_query": name_query, "category_tags": category_tags},
                    "count_returned": 2,
                    "cap_hit": False,
                    "timeout": False,
                    "source": "live",
                },
            })
        return [nearest_brand_only, farther_named_branch], "live"

    monkeypatch.setattr("backend.app.resolver.fetch_landmark_candidates", fake_fetch_candidates)
    with patch(
        "backend.app.layer.get_guidance",
        new=AsyncMock(return_value={"steps": [{"text": "Location shared."}], "distance_m": 0}),
    ):
        await process_utterance(st, "driver", "kahan ho?", "hi")
        result = await process_utterance(
            st,
            "customer",
            "main Axis Bank ke saamne hoon",
            "hi",
            gps=gps,
        )

    chosen = next(row["data"]["chosen"] for row in result["trace"] if row["step"] == "chosen_candidate")
    assert chosen and chosen["lat"] == pytest.approx(nearest_brand_only["lat"]), (
        "Nearest Axis branch was not selected. Diagnostic trace: "
        + json.dumps(result["trace"], ensure_ascii=False)
    )
    intent_trace = next(row for row in result["trace"] if row["step"] == "intent")
    assert intent_trace["data"]["context_override"] is True
    assert intent_trace["data"]["entities"]["context_override"] == "driver_just_asked_location"
    notify = next(action for action in result["actions"] if action["kind"] == "notify")
    assert notify["payload"]["lat"] == pytest.approx(result["pin"]["lat"])
    assert notify["payload"]["lng"] == pytest.approx(result["pin"]["lng"])
    assert notify["payload"]["digipin"] == result["digipin"]
    assert notify["payload"]["distance_m"] is None
