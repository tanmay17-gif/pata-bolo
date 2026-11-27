"""
Pata Bolo – Rule-based landmark phrase parser.

Input: raw transcript string + language code
Output: list of ParsedLandmark dicts

Relations: front_or_opposite, opposite, behind, near, above, below, inside, after
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel

# ── Load lexicon ─────────────────────────────────────────────────────────────
_LEXICON_PATH = Path(__file__).parent / "lexicon.json"
with _LEXICON_PATH.open(encoding="utf-8") as _f:
    LEXICON: dict = json.load(_f)

# ── Filler words to strip ────────────────────────────────────────────────────
_FILLERS = [
    r"\bmain\b", r"\bhoon\b", r"\byahan\b", r"\bI'm\b", r"\bI am\b",
    r"\bmee\b", r"\bmi\b", r"\baahein\b", r"\bahe\b",   # Marathi
    r"\bnaan\b", r"\birukken\b", r"\birukkaen\b",        # Tamil
    r"\bमैं\b", r"\bहूँ\b", r"\bयहाँ\b", r"\bमी\b", r"\bआहे\b",
    r"\bat\b",
]
_FILLER_RE = re.compile("|".join(_FILLERS), re.IGNORECASE | re.UNICODE)

# ── Category keywords ────────────────────────────────────────────────────────
_CATEGORY_KEYWORDS: list[tuple[str, list[str]]] = [
    ("place_of_worship", [
        "mandir", "temple", "kovil", "koil", "masjid", "mosque",
        "church", "gurudwara", "dargah", "मंदिर", "मस्जिद", "गुरुद्वारा",
        "கோவில்", "மசூதி",
    ]),
    ("school", [
        "school", "vidyalaya", "शाळा", "शाला", "स्कूल", "பள்ளி", "school",
    ]),
    ("hospital", [
        "hospital", "dawakhana", "clinic", "nursing home", "अस्पताल",
        "दवाखाना", "மருத்துவமனை",
    ]),
    ("fuel_station", [
        "petrol pump", "petrol station", "fuel station", "pump",
        "பெட்ரோல்",
    ]),
    ("bank", ["bank", "atm", "बैंक", "बँक", "வங்கி"]),
    ("bus_stop", [
        "bus stand", "bus stop", "station", "bus adda", "बस स्टैंड",
        "பஸ் ஸ்டாண்ட்",
    ]),
    ("intersection", [
        "chowk", "circle", "naka", "tiraha", "chahuraaha", "चौक", "नाका",
    ]),
    ("bakery", ["bakery", "bakers", "bread"]),
    ("sweets", ["sweets", "mithai", "मिठाई"]),
    ("pharmacy", ["medical", "pharmacy", "chemist", "dawai", "दवाई"]),
    ("tea_shop", ["chai", "tea", "चाय"]),
    ("grocery", ["kirana", "grocery", "general store", "किराना"]),
    ("paan_shop", ["paan", "pan shop", "पान"]),
]

# ── Colour/size hints ────────────────────────────────────────────────────────
_COLOUR_WORDS = {
    "neela": "blue", "blue": "blue", "नीला": "blue", "नीली": "blue",
    "laal": "red", "red": "red", "लाल": "red",
    "hara": "green", "green": "green", "हरा": "green",
    "peela": "yellow", "yellow": "yellow", "पीला": "yellow",
    "safed": "white", "white": "white", "सफेद": "white",
    "kala": "black", "black": "black", "काला": "black",
    "narangi": "orange", "orange": "orange",
}
_SIZE_WORDS = {
    "bada": "big", "big": "big", "बड़ा": "big",
    "chota": "small", "small": "small", "छोटा": "small",
    "purana": "old", "old": "old", "पुराना": "old",
}


class ParsedLandmark(BaseModel):
    text: str
    relation: str
    category: Optional[str] = None
    hints: dict = {}
    extras: dict = {}


def _normalise(text: str) -> str:
    """NFKC normalise, lowercase, strip fillers."""
    text = unicodedata.normalize("NFKC", text)
    text = text.lower()
    text = _FILLER_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _infer_category(text: str) -> Optional[str]:
    tl = text.lower()
    for category, keywords in _CATEGORY_KEYWORDS:
        for kw in keywords:
            if kw.lower() in tl:
                return category
    return None


def _extract_hints(text: str) -> tuple[dict, str]:
    """Return (hints_dict, cleaned_text)."""
    hints: dict = {}
    tl = text.lower()
    for word, colour in _COLOUR_WORDS.items():
        if word in tl:
            hints["color"] = colour
            text = re.sub(re.escape(word), "", text, flags=re.IGNORECASE)
    for word, size in _SIZE_WORDS.items():
        if word in tl:
            hints["size"] = size
            text = re.sub(re.escape(word), "", text, flags=re.IGNORECASE)
    return hints, text.strip()


def _extract_extras(text: str) -> tuple[dict, str]:
    """Extract gate/floor/wing extras."""
    extras: dict = {}
    # Gate: "doosra gate", "second gate", "gate 2"
    gate_match = re.search(
        r"(doosra|teesra|dusra|second|third|2nd|3rd|gate\s*\d+|\d+\s*(?:st|nd|rd|th)?\s*gate)",
        text, re.IGNORECASE
    )
    if gate_match:
        raw = gate_match.group(0)
        num = re.search(r"\d", raw)
        extras["gate"] = int(num.group()) if num else raw
        text = text[:gate_match.start()] + text[gate_match.end():]

    # Floor: "teesri manzil", "3rd floor"
    floor_match = re.search(
        r"(pehli|doosri|teesri|first|second|third|\d+)\s*(?:manzil|floor|maal|fl\.?)",
        text, re.IGNORECASE
    )
    if floor_match:
        raw = floor_match.group(1)
        num_map = {"pehli": 1, "doosri": 2, "teesri": 3, "first": 1, "second": 2, "third": 3}
        extras["floor"] = num_map.get(raw.lower(), int(raw) if raw.isdigit() else raw)
        text = text[:floor_match.start()] + text[floor_match.end():]

    return extras, text.strip()


def _build_all_markers(lang: str) -> list[tuple[str, str, str]]:
    """
    Returns [(relation, marker, position)] sorted longest-first.
    position is 'pre' (en) or 'post' (others).
    """
    result = []
    position = "pre" if lang == "en" else "post"
    # Always include English and the target language
    for lng in ["en", lang] if lang != "en" else ["en"]:
        lang_markers = LEXICON.get(lng, {})
        for relation, markers in lang_markers.items():
            for marker in markers:
                result.append((relation, marker.lower(), "pre" if lng == "en" else "post"))
    # Sort: longest marker first to avoid partial matches
    result.sort(key=lambda x: len(x[1]), reverse=True)
    return result


def _split_by_comma_and_conjunctions(text: str) -> list[str]:
    """Split transcript on commas, 'aur', 'and', 'tatha'."""
    parts = re.split(r",|\baur\b|\band\b|\btatha\b", text, flags=re.IGNORECASE)
    return [p.strip() for p in parts if p.strip()]


def parse_transcript(transcript: str, lang: str = "hi") -> List[dict]:
    """
    Parse a spoken address transcript into structured landmark objects.
    Returns a list of dicts matching ParsedLandmark schema.
    """
    norm = _normalise(transcript)
    # Extract area hints (e.g. "Andheri mein")
    area_hint = None
    area_match = re.search(r"(\w+)\s+mein\b", norm, re.IGNORECASE)
    if area_match:
        area_hint = area_match.group(1)

    segments = _split_by_comma_and_conjunctions(norm)
    all_markers = _build_all_markers(lang)

    landmarks: list[dict] = []

    for segment in segments:
        matched = False
        for relation, marker, position in all_markers:
            if marker not in segment:
                continue
            # Split on the marker
            parts = segment.split(marker, 1)
            if position == "post":
                # landmark is before the marker
                lm_text = parts[0].strip()
                remainder = parts[1].strip() if len(parts) > 1 else ""
            else:
                # English: marker precedes the landmark
                lm_text = parts[1].strip() if len(parts) > 1 else ""
                remainder = parts[0].strip()

            if not lm_text:
                continue

            hints, lm_text = _extract_hints(lm_text)
            extras, lm_text = _extract_extras(lm_text)
            if area_hint:
                extras["area_hint"] = area_hint

            category = _infer_category(lm_text) or _infer_category(segment)

            lm = ParsedLandmark(
                text=lm_text.strip(),
                relation=relation,
                category=category,
                hints=hints,
                extras=extras,
            )
            landmarks.append(lm.model_dump())
            matched = True
            break

        if not matched and segment:
            # Treat the whole segment as a near landmark
            hints, seg = _extract_hints(segment)
            extras, seg = _extract_extras(seg)
            if area_hint:
                extras["area_hint"] = area_hint
            category = _infer_category(seg)
            if seg:
                landmarks.append(ParsedLandmark(
                    text=seg,
                    relation="near",
                    category=category,
                    hints=hints,
                    extras=extras,
                ).model_dump())

    return landmarks
