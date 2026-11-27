"""
Tests for Phase 3 driver guidance: landmark annotation in hi/en/mr/ta,
no landmark reuse, alternate landmark for "phir se bolo", and /api/guide query param.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.guidance import annotate_steps_with_landmarks, get_guidance
from backend.app.main import app

_FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "demo_overpass.json"
with _FIXTURE_PATH.open(encoding="utf-8") as _f:
    _ELEMENTS = json.load(_f)["elements"]


def test_annotate_3_plus_landmark_steps_no_reuse_and_alt():
    # 4 maneuvers near fixture landmarks (Hari Sweets, Neela Mandir, Sai Hospital, Axis Bank ATM)
    raw_steps = [
        {"maneuver_type": "turn", "modifier": "left", "lat": 19.0760, "lng": 72.8777, "distance_m": 150},
        {"maneuver_type": "turn", "modifier": "right", "lat": 19.0765, "lng": 72.8780, "distance_m": 120},
        {"maneuver_type": "turn", "modifier": "left", "lat": 19.0763, "lng": 72.8783, "distance_m": 90},
        {"maneuver_type": "turn", "modifier": "right", "lat": 19.0755, "lng": 72.8770, "distance_m": 80},
        {"maneuver_type": "arrive", "modifier": "", "lat": 19.0756, "lng": 72.8772, "distance_m": 0},
    ]

    hi_steps = annotate_steps_with_landmarks(raw_steps, _ELEMENTS, "hi", "Hari Sweets ke saamne")
    ta_steps = annotate_steps_with_landmarks(raw_steps, _ELEMENTS, "ta", "Hari Sweets ke saamne")

    hi_landmarks = [s["landmark"] for s in hi_steps if s["landmark"]]
    assert len(hi_landmarks) >= 3, f"Expected 3+ landmark steps, got {hi_steps}"
    assert len(hi_landmarks) == len(set(hi_landmarks)), "Landmarks should not be reused"

    # Tamil steps should have Tamil turn phrasing and landmarks
    ta_landmarks = [s["landmark"] for s in ta_steps if s["landmark"]]
    assert len(ta_landmarks) >= 3
    assert "திரும்புங்கள்" in ta_steps[0]["text"] or "கடந்து" in ta_steps[0]["text"]

    # "phir se bolo" alternate text differs from primary text
    assert hi_steps[0]["alt_text"] != hi_steps[0]["text"]
    if hi_steps[0]["alt_landmark"]:
        assert hi_steps[0]["alt_landmark"] != hi_steps[0]["landmark"]


@pytest.mark.asyncio
async def test_guidance_fallback_offline():
    res = await get_guidance(
        from_lat=19.0750,
        from_lng=72.8770,
        to_lat=19.0765,
        to_lng=72.8780,
        lang="hi",
        customer_phrase="Neela Mandir ke peeche",
        use_fixture=True,
    )
    assert res["distance_m"] > 0
    assert len(res["steps"]) >= 2
    assert "पहुँच गए" in res["steps"][-1]["text"]


def test_api_guide_query_alias(monkeypatch):
    from backend.app.config import settings
    monkeypatch.setattr(settings, "demo_fixture", "1")
    with TestClient(app) as c:
        resp = c.get("/api/guide?from=19.0750,72.8770&to=19.0765,72.8780&lang=en&phrase=Hari+Sweets")
        assert resp.status_code == 200
        data = resp.json()
        assert "steps" in data and len(data["steps"]) >= 1
        assert "distance_m" in data
        assert "Hari Sweets" in data["steps"][-1]["text"]
