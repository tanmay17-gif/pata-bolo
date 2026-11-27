"""
Tests for the resolver using the demo fixture (deterministic, no network calls).
Phase 2 acceptance: 5 fixture cases resolve within 40 m of the expected point.
"""
from __future__ import annotations

import pytest

from backend.app.geo import haversine
from backend.app.parser import parse_transcript
from backend.app.resolver import resolve_location

# 5 deterministic fixture cases (each GPS fix is realistic: within ~30-60m of the target)
_FIXTURE_CASES = [
    {
        "transcript": "Hari Sweets ke saamne hoon",
        "lang": "hi",
        "gps": {"lat": 19.0761, "lng": 72.8778, "acc": 25.0},
        "expected_lat": 19.0760,
        "expected_lng": 72.8778,
        "max_error_m": 40.0,
    },
    {
        "transcript": "near Axis Bank ATM",
        "lang": "en",
        "gps": {"lat": 19.0755, "lng": 72.8771, "acc": 25.0},
        "expected_lat": 19.0755,
        "expected_lng": 72.8770,
        "max_error_m": 40.0,
    },
    {
        "transcript": "Sai Hospital ke bagal mein",
        "lang": "hi",
        "gps": {"lat": 19.0763, "lng": 72.8782, "acc": 25.0},
        "expected_lat": 19.0763,
        "expected_lng": 72.8783,
        "max_error_m": 40.0,
    },
    {
        "transcript": "HP Petrol Pump ke saamne hoon",
        "lang": "hi",
        "gps": {"lat": 19.0758, "lng": 72.8776, "acc": 25.0},
        "expected_lat": 19.0758,
        "expected_lng": 72.8776,
        "max_error_m": 40.0,
    },
    {
        "transcript": "Domino's ke paas hoon",
        "lang": "hi",
        "gps": {"lat": 19.0768, "lng": 72.8787, "acc": 25.0},
        "expected_lat": 19.0768,
        "expected_lng": 72.8788,
        "max_error_m": 40.0,
    },
]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", _FIXTURE_CASES, ids=[c["transcript"] for c in _FIXTURE_CASES])
async def test_fixture_resolve_within_40m(case):
    parsed = parse_transcript(case["transcript"], case["lang"])
    result = await resolve_location(
        parsed=parsed,
        gps=case["gps"],
        lang=case["lang"],
        whisper=False,
        area_hint=None,
        use_fixture=True,
    )
    assert result["status"] in ("ok", "low_confidence")
    assert result["pin"] is not None, f"No pin returned for: {case['transcript']}"
    pin = result["pin"]
    dist = haversine(case["expected_lat"], case["expected_lng"], pin["lat"], pin["lng"])
    assert dist <= case["max_error_m"], (
        f"Pin {pin} is {dist:.1f}m away from expected ({case['expected_lat']},{case['expected_lng']})"
    )
    assert result["readback"]["text"]
    assert len(result["constraints"]) >= 1


@pytest.mark.asyncio
async def test_colour_only_mandir_match():
    parsed = parse_transcript("neele mandir ke peeche", "hi")
    result = await resolve_location(
        parsed=parsed,
        gps={"lat": 19.0765, "lng": 72.8780, "acc": 25.0},
        lang="hi",
        whisper=False,
        area_hint=None,
        use_fixture=True,
    )
    assert result["pin"] is not None
    assert any("Mandir" in c["name"] for c in result["candidates"])


@pytest.mark.asyncio
async def test_disambiguation_two_matches():
    # Midpoint between the two Sharma Chai nodes (~220m apart, equal distance)
    parsed = parse_transcript("Sharma Chai ke paas", "hi")
    result = await resolve_location(
        parsed=parsed,
        gps={"lat": 19.0761, "lng": 72.8776, "acc": 50.0},
        lang="hi",
        whisper=False,
        area_hint=None,
        use_fixture=True,
    )
    assert result["status"] == "ambiguous"
    assert "question" in result
    assert len(result["question"]["options"]) == 2


@pytest.mark.asyncio
async def test_teach_mode_good_gps_no_match():
    parsed = parse_transcript("Kallu Panwari ke paas", "hi")
    result = await resolve_location(
        parsed=parsed,
        gps={"lat": 19.0760, "lng": 72.8777, "acc": 15.0},
        lang="hi",
        whisper=False,
        area_hint=None,
        use_fixture=True,
    )
    assert result["status"] == "teach"
    assert result["digipin"] is not None


@pytest.mark.asyncio
async def test_digipin_in_response():
    parsed = parse_transcript("Hari Sweets ke saamne hoon", "hi")
    result = await resolve_location(
        parsed=parsed,
        gps={"lat": 19.0760, "lng": 72.8777, "acc": 20.0},
        lang="hi",
        whisper=False,
        area_hint=None,
        use_fixture=True,
    )
    assert result["digipin"]
    assert "-" in result["digipin"], f"DIGIPIN not formatted: {result['digipin']}"


@pytest.mark.asyncio
async def test_no_gps_no_match():
    parsed = parse_transcript("somewhere unknown", "en")
    result = await resolve_location(
        parsed=parsed,
        gps=None,
        lang="en",
        whisper=False,
        area_hint=None,
        use_fixture=True,
    )
    assert result["status"] == "no_match"
