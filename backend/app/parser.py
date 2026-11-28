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
CATEGORY_LEXICON: dict[str, dict] = LEXICON.get("categories", {})

# ── Filler words to strip ────────────────────────────────────────────────────
_FILLERS = [
    r"\bmain\b", r"\bmai\b", r"\bhoon\b", r"\bhun\b", r"\bhu\b", r"\byahan\b", r"\byahaan\b",
    r"\babhi\b", r"\bkhada\b", r"\bkhadi\b", r"\bhai\b", r"\bhain\b", r"\bho\b",
    r"\bi['’]?m\s+at\b", r"\bi['’]?m\b", r"\bi am\b", r"\bwe are\b", r"\bhere\b",
    r"\bmee\b", r"\bmi\b", r"\bme\b", r"\baahe\b", r"\bahe\b", r"\baahet\b", r"\baahes\b",
    r"\bithe\b", r"\bubha\b", r"\bubhi\b",
    r"\bnaan\b", r"\bnan\b", r"\birukken\b", r"\birukkaen\b", r"\birukiren\b", r"\birukkiren\b",
    r"\binga\b", r"\binge\b",
    r"(?<!\w)मैं(?!\w)", r"(?<!\w)हूँ(?!\w)", r"(?<!\w)हूं(?!\w)", r"(?<!\w)हुं(?!\w)", r"(?<!\w)यहाँ(?!\w)", r"(?<!\w)यहां(?!\w)", r"(?<!\w)अभी(?!\w)", r"(?<!\w)हैं(?!\w)", r"(?<!\w)है(?!\w)",
    r"(?<!\w)मी(?!\w)", r"(?<!\w)आहे(?!\w)", r"(?<!\w)आहेत(?!\w)", r"(?<!\w)इथे(?!\w)", r"(?<!\w)उभा(?!\w)", r"(?<!\w)उभी(?!\w)",
    r"(?<!\w)நான்(?!\w)", r"(?<!\w)இருக்கேன்(?!\w)", r"(?<!\w)இருக்கிறேன்(?!\w)", r"(?<!\w)இருக்கின்றேன்(?!\w)", r"(?<!\w)இங்கே(?!\w)", r"(?<!\w)இங்க(?!\w)",
    r"\bat\b",
]
_FILLER_RE = re.compile("|".join(_FILLERS), re.IGNORECASE | re.UNICODE)

# Words that look like "<word> mein" but are NOT area names
_NON_AREA_WORDS = {
    "bagal", "gali", "pass", "paas", "beech", "andar", "baad", "saamne", "peeche",
    "front", "back", "side", "bazaar", "market", "बगल", "गली", "पास", "अंदर",
}

# ── Colour/size hints ────────────────────────────────────────────────────────
# Keep colour parsing separate from filler removal because descriptors can be part of names.
_COLOUR_WORDS = {
    "neela": "blue", "neele": "blue", "neeli": "blue", "blue": "blue",
    "नीला": "blue", "नीले": "blue", "नीली": "blue",
    "laal": "red", "lal": "red", "red": "red", "लाल": "red",
    "hara": "green", "hare": "green", "green": "green", "हरा": "green",
    "peela": "yellow", "peele": "yellow", "peeli": "yellow", "yellow": "yellow",
    "पीला": "yellow", "पीले": "yellow", "पीली": "yellow",
    "safed": "white", "white": "white", "सफेद": "white",
    "kala": "black", "kale": "black", "kali": "black", "black": "black",
    "काला": "black", "काले": "black", "काली": "black",
    "narangi": "orange", "orange": "orange", "नारंगी": "orange",
}
_SIZE_WORDS = {
    "bada": "big", "bade": "big", "badi": "big", "big": "big",
    "बड़ा": "big", "बड़े": "big", "बड़ी": "big",
    "chota": "small", "chote": "small", "choti": "small", "small": "small",
    "छोटा": "small", "छोटे": "small", "छोटी": "small",
    "purana": "old", "purane": "old", "purani": "old", "old": "old",
    "पुराना": "old", "पुराने": "old", "पुरानी": "old",
}

_ORDINAL_MAP = {
    "ground": 0, "g": 0,
    "pehla": 1, "pehli": 1, "pahla": 1, "pahli": 1, "first": 1, "1st": 1, "1": 1, "एक": 1,
    "doosra": 2, "doosri": 2, "dusra": 2, "dusri": 2, "second": 2, "2nd": 2, "2": 2, "दो": 2,
    "teesra": 3, "teesri": 3, "tisra": 3, "tisri": 3, "third": 3, "3rd": 3, "3": 3, "तीन": 3,
    "chautha": 4, "chauthi": 4, "fourth": 4, "4th": 4, "4": 4,
    "paanchva": 5, "paanchvi": 5, "fifth": 5, "5th": 5, "5": 5,
}


class ParsedLandmark(BaseModel):
    text: str
    relation: str
    category: Optional[str] = None
    name_query: Optional[str] = None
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
    tl = unicodedata.normalize("NFKC", text).lower()
    matches: list[tuple[int, str]] = []
    # Prefer the most specific keyword actually spoken. This lets "metro station"
    # beat the generic "station" alias and "bank" beat a trailing "ATM" suffix.
    for category, config in CATEGORY_LEXICON.items():
        for kw in config.get("keywords", []):
            pattern = r"(?<!\w)" + re.escape(kw.lower()) + r"(?!\w)"
            if re.search(pattern, tl, flags=re.UNICODE):
                matches.append((len(kw), category))
    return max(matches, default=(0, None))[1]


def _strip_word(text: str, word: str) -> str:
    """Strip whole word (ASCII or Unicode) safely."""
    pattern = r"(?<!\w)" + re.escape(word) + r"(?!\w)"
    return re.sub(pattern, " ", text, flags=re.IGNORECASE | re.UNICODE)


def _name_query_without_categories(text: str) -> str:
    """Remove generic OSM category words while preserving a spoken proper name."""
    keywords = sorted(
        {
            str(keyword)
            for config in CATEGORY_LEXICON.values()
            for keyword in config.get("keywords", [])
        },
        key=len,
        reverse=True,
    )
    cleaned = text
    for keyword in keywords:
        cleaned = _strip_word(cleaned, keyword)
    return re.sub(r"\s+", " ", cleaned).strip(" ,.-")


def _extract_hints(text: str) -> tuple[dict, str]:
    """Return (hints_dict, cleaned_text)."""
    hints: dict = {}
    for word, colour in _COLOUR_WORDS.items():
        pattern = r"(?<!\w)" + re.escape(word) + r"(?!\w)"
        if re.search(pattern, text, flags=re.IGNORECASE | re.UNICODE):
            hints["color"] = colour
            text = _strip_word(text, word)
    for word, size in _SIZE_WORDS.items():
        pattern = r"(?<!\w)" + re.escape(word) + r"(?!\w)"
        if re.search(pattern, text, flags=re.IGNORECASE | re.UNICODE):
            hints["size"] = size
            text = _strip_word(text, word)
    return hints, re.sub(r"\s+", " ", text).strip()


def _parse_ordinal(token: str) -> int | str:
    t = token.lower().strip()
    if t in _ORDINAL_MAP:
        return _ORDINAL_MAP[t]
    m = re.search(r"\d+", t)
    if m:
        return int(m.group())
    return token


def _extract_extras(text: str) -> tuple[dict, str]:
    """Extract gate/floor/wing extras from a text span."""
    extras: dict = {}

    # Gate: "doosra gate", "second gate", "gate 2", "2nd gate"
    gate_pre = re.search(
        r"\b(pehla|pahla|doosra|dusra|teesra|tisra|chautha|first|second|third|fourth|\d+(?:st|nd|rd|th)?)\s*(?:gate|गेट)\b",
        text, re.IGNORECASE | re.UNICODE,
    )
    gate_post = re.search(
        r"\b(?:gate|गेट)\s*(?:no\.?|number)?\s*(\d+|[a-d])\b",
        text, re.IGNORECASE | re.UNICODE,
    )
    if gate_pre:
        extras["gate"] = _parse_ordinal(gate_pre.group(1))
        text = text[:gate_pre.start()] + " " + text[gate_pre.end():]
    elif gate_post:
        extras["gate"] = _parse_ordinal(gate_post.group(1))
        text = text[:gate_post.start()] + " " + text[gate_post.end():]

    # Floor: "teesri manzil", "3rd floor", "ground floor"
    floor_match = re.search(
        r"\b(ground|pehli|pahli|doosri|dusri|teesri|tisri|chauthi|first|second|third|fourth|fifth|\d+(?:st|nd|rd|th)?)\s*(?:manzil|floor|mala|fl\.?|मंजिल)\b",
        text, re.IGNORECASE | re.UNICODE,
    )
    if floor_match:
        extras["floor"] = _parse_ordinal(floor_match.group(1))
        text = text[:floor_match.start()] + " " + text[floor_match.end():]

    # Wing: "b wing", "wing a"
    wing_pre = re.search(r"\b([a-z0-9]{1,2})\s+wing\b", text, re.IGNORECASE)
    wing_post = re.search(r"\bwing\s+([a-z0-9]{1,2})\b", text, re.IGNORECASE)
    if wing_pre:
        extras["wing"] = wing_pre.group(1).upper()
        text = text[:wing_pre.start()] + " " + text[wing_pre.end():]
    elif wing_post:
        extras["wing"] = wing_post.group(1).upper()
        text = text[:wing_post.start()] + " " + text[wing_post.end():]

    return extras, re.sub(r"\s+", " ", text).strip()


def _build_all_markers(lang: str) -> list[tuple[str, str, str]]:
    """
    Returns [(relation, marker, position)] sorted longest-first.
    position is 'pre' (en) or 'post' (others).
    """
    result = []
    langs = ["en", lang] if lang != "en" else ["en"]
    for lng in langs:
        lang_markers = LEXICON.get(lng, {})
        for relation, markers in lang_markers.items():
            for marker in markers:
                result.append((relation, marker.lower(), "pre" if lng == "en" else "post"))
    # Sort longest marker first so "ke bagal wali gali mein" matches before "ke bagal"
    result.sort(key=lambda x: len(x[1]), reverse=True)
    return result


def _split_by_comma_and_conjunctions(text: str) -> list[str]:
    """Split transcript on commas, 'aur', 'and', 'tatha', 'ani', 'மற்றும்'."""
    parts = re.split(r",|\baur\b|\band\b|\btatha\b|\bani\b|आणि|और|மற்றும்", text, flags=re.IGNORECASE | re.UNICODE)
    return [p.strip() for p in parts if p.strip()]


def _clean_landmark_text(text: str) -> str:
    """Clean leading/trailing connectors without harming the core landmark name."""
    text = re.sub(r"^(?:in|at|on|near|of|the|a|an)\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+(?:ke|ki|ka|wali|wale|gali|mein|के|की|का|च्या|चा|ची)$", "", text, flags=re.IGNORECASE | re.UNICODE)
    # Remove Marathi genitive suffix if trailing directly (e.g. शाळेच्या -> शाळे)
    text = re.sub(r"च्या$", "", text)
    return re.sub(r"\s+", " ", text).strip(" ,.-")


def parse_transcript(transcript: str, lang: str = "hi") -> List[dict]:
    """
    Parse a spoken address transcript into structured landmark objects.
    Returns a list of dicts matching ParsedLandmark schema.
    """
    norm = _normalise(transcript)

    # Extract area hints without treating spatial markers such as "bagal mein" as places.
    area_hint = None
    for m in re.finditer(r"(\w+)\s+mein\b", norm, re.IGNORECASE | re.UNICODE):
        candidate_area = m.group(1).lower()
        if candidate_area not in _NON_AREA_WORDS:
            area_hint = m.group(1)
            break
    if not area_hint:
        en_area = re.search(r"\bin\s+([a-z]{3,})\b", norm, re.IGNORECASE)
        if en_area and en_area.group(1).lower() not in ("front", "back", "the"):
            area_hint = en_area.group(1)

    segments = _split_by_comma_and_conjunctions(norm)
    all_markers = _build_all_markers(lang)

    landmarks: list[dict] = []

    for segment in segments:
        matched = False
        for relation, marker, position in all_markers:
            if marker not in segment:
                continue

            parts = segment.split(marker, 1)
            if position == "post":
                lm_text = parts[0].strip()
                remainder = parts[1].strip() if len(parts) > 1 else ""
            else:
                lm_text = parts[1].strip() if len(parts) > 1 else ""
                remainder = parts[0].strip()

            if not lm_text:
                continue

            # Extract extras from both landmark span and remainder
            extras_lm, lm_text = _extract_extras(lm_text)
            extras_rem, remainder = _extract_extras(remainder)
            extras = {**extras_lm, **extras_rem}
            if area_hint:
                lm_text = re.sub(
                    r"^" + re.escape(area_hint) + r"\s+(?:mein|in)\s+",
                    "",
                    lm_text,
                    flags=re.IGNORECASE | re.UNICODE,
                ).strip()
            if area_hint and lm_text.lower() != area_hint.lower():
                extras["area_hint"] = area_hint

            hints, lm_text = _extract_hints(lm_text)
            category = _infer_category(lm_text) or _infer_category(segment)
            cleaned = _clean_landmark_text(lm_text)

            if not cleaned:
                # Try restoring category word if colour stripping removed everything
                cleaned = lm_text.strip()
            if not cleaned:
                continue

            lm = ParsedLandmark(
                text=cleaned,
                relation=relation,
                category=category,
                name_query=_name_query_without_categories(cleaned) or None,
                hints=hints,
                extras=extras,
            )
            landmarks.append(lm.model_dump())
            matched = True
            break

        if not matched and segment:
            extras, seg = _extract_extras(segment)
            hints, seg = _extract_hints(seg)
            seg_clean = _clean_landmark_text(seg)

            # If this segment ONLY contained extras (e.g. ", doosra gate" or ", teesri manzil"),
            # attach those extras to the previous landmark instead of creating a dummy landmark!
            if extras and not seg_clean and landmarks:
                landmarks[-1]["extras"].update(extras)
                continue

            if not seg_clean:
                continue

            if area_hint and seg_clean.lower() != area_hint.lower():
                extras["area_hint"] = area_hint
            category = _infer_category(seg_clean)
            landmarks.append(ParsedLandmark(
                text=seg_clean,
                relation="near",
                category=category,
                name_query=_name_query_without_categories(seg_clean) or None,
                hints=hints,
                extras=extras,
            ).model_dump())

    return landmarks
