"""
Tests for the rule-based parser against 20 golden phrases and targeted edge cases.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.app.parser import parse_transcript

_FIXTURES = Path(__file__).parent.parent / "fixtures" / "golden_phrases.json"


def _load_golden():
    with _FIXTURES.open(encoding="utf-8") as f:
        return json.load(f)


@pytest.mark.parametrize("case", _load_golden(), ids=lambda c: f"golden_{c['id']}")
def test_golden_phrase(case):
    result = parse_transcript(case["transcript"], case["lang"])
    expected = case["expected"]
    assert len(result) >= len(expected), (
        f"Expected at least {len(expected)} landmarks for '{case['transcript']}', got {result}"
    )

    for idx, exp in enumerate(expected):
        got = result[idx]
        assert got["relation"] == exp["relation"], (
            f"Case {case['id']} [{idx}]: expected relation {exp['relation']}, got {got['relation']} ({got})"
        )
        if "text" in exp:
            assert exp["text"].lower() in got["text"].lower(), (
                f"Case {case['id']} [{idx}]: expected '{exp['text']}' in '{got['text']}'"
            )
        if "category" in exp:
            assert got["category"] == exp["category"], (
                f"Case {case['id']} [{idx}]: expected category {exp['category']}, got {got['category']}"
            )
        if "hints" in exp:
            for hk, hv in exp["hints"].items():
                assert got["hints"].get(hk) == hv, (
                    f"Case {case['id']} [{idx}]: expected hint {hk}={hv}, got {got['hints']}"
                )
        if "extras" in exp:
            for ek, ev in exp["extras"].items():
                assert got["extras"].get(ek) == ev, (
                    f"Case {case['id']} [{idx}]: expected extra {ek}={ev}, got {got['extras']}"
                )


def test_hindi_basic():
    result = parse_transcript("Hari Sweets ke saamne hoon", "hi")
    assert len(result) >= 1
    assert result[0]["relation"] == "front_or_opposite"
    assert "hari sweets" in result[0]["text"].lower()


def test_hari_not_stripped_as_color():
    result = parse_transcript("Hari Sweets ke saamne", "hi")
    assert "hari sweets" in result[0]["text"].lower()
    assert "color" not in result[0]["hints"]


def test_colour_hint_blue():
    result = parse_transcript("neele mandir ke peeche", "hi")
    assert len(result) >= 1
    assert result[0]["hints"].get("color") == "blue"
    assert result[0]["category"] == "place_of_worship"


def test_gate_extra():
    result = parse_transcript("hospital ke bagal mein doosra gate", "hi")
    assert len(result) == 1
    assert result[0]["extras"].get("gate") == 2
    assert "area_hint" not in result[0]["extras"]


def test_floor_extra():
    result = parse_transcript("Domino's ke upar teesri manzil", "hi")
    assert len(result) == 1
    assert result[0]["extras"].get("floor") == 3


def test_category_inference():
    result = parse_transcript("mandir ke saamne hoon", "hi")
    assert len(result) >= 1
    assert result[0]["category"] == "place_of_worship"


def test_name_query_keeps_brand_while_category_is_structured():
    result = parse_transcript("main Axis Bank ke saamne hoon", "hi")
    assert result[0]["category"] == "bank"
    assert result[0]["name_query"] == "axis"


def test_area_hint_is_not_part_of_landmark_query():
    result = parse_transcript("Andheri mein Metro station ke neeche", "hi")
    assert result[0]["text"] == "metro station"
    assert result[0]["category"] == "bus_stop"
    assert result[0]["name_query"] is None
    assert result[0]["extras"]["area_hint"] == "andheri"


def test_marathi_near():
    result = parse_transcript("मंदिराजवळ आहे", "mr")
    assert len(result) >= 1
    assert result[0]["relation"] == "near"


def test_tamil_opposite():
    result = parse_transcript("பஸ் ஸ்டாண்ட் எதிரில் இருக்கேன்", "ta")
    assert len(result) >= 1
    assert result[0]["relation"] == "front_or_opposite"


def test_phonetic_devanagari_english_relation_and_college_category():
    result = parse_transcript("इन फ्रंट का Sharma कॉलेज", "hi")
    assert len(result) == 1
    assert result[0]["text"] == "sharma"
    assert result[0]["name_query"] == "sharma"
    assert result[0]["name_query_latin"] == "sharma"
    assert result[0]["category"] == "school"
    assert result[0]["relation"] == "front_or_opposite"


def test_devanagari_name_lookup_drops_academic_schwa_for_common_place_spelling():
    result = parse_transcript("खालसा कॉलेज के नीचे", "hi")
    assert len(result) == 1
    assert result[0]["text"] == "खालसा कॉलेज"
    assert result[0]["name_query"] == "खालसा"
    assert result[0]["name_query_latin"] == "khalsa"
    assert result[0]["category"] == "school"
    assert result[0]["relation"] == "below"


def test_multiple_landmarks():
    result = parse_transcript("Hari Sweets ke saamne hoon, neele mandir ke peeche", "hi")
    assert len(result) == 2


def test_filler_stripped():
    r1 = parse_transcript("Main Hari Sweets ke saamne hoon", "hi")
    r2 = parse_transcript("Hari Sweets ke saamne", "hi")
    assert r1[0]["text"] == r2[0]["text"] == "hari sweets"
