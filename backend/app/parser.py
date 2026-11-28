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

from indic_transliteration.sanscript import (
    BENGALI, DEVANAGARI, GUJARATI, GURMUKHI, IAST, KANNADA,
    MALAYALAM, ORIYA, TAMIL, TELUGU, transliterate,
)
from pydantic import BaseModel

# ── Load lexicon ─────────────────────────────────────────────────────────────
_LEXICON_PATH = Path(__file__).parent / "lexicon.json"
with _LEXICON_PATH.open(encoding="utf-8") as _f:
    LEXICON: dict = json.load(_f)
CATEGORY_LEXICON: dict[str, dict] = LEXICON.get("categories", {})

_SCRIPT_SCHEMES = (
    (0x0900, 0x097F, DEVANAGARI), (0x0980, 0x09FF, BENGALI),
    (0x0A00, 0x0A7F, GURMUKHI), (0x0A80, 0x0AFF, GUJARATI),
    (0x0B00, 0x0B7F, ORIYA), (0x0B80, 0x0BFF, TAMIL),
    (0x0C00, 0x0C7F, TELUGU), (0x0C80, 0x0CFF, KANNADA),
    (0x0D00, 0x0D7F, MALAYALAM),
)
_PHONETIC_WORDS = {
    "ina": "in", "franta": "front", "frant": "front",
    "koleja": "college", "kolej": "college", "skula": "school",
    "bainka": "bank", "banka": "bank", "niyara": "near",
    "neksta": "next", "bihainda": "behind",
}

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
    name_query_latin: Optional[str] = None
    hints: dict = {}
    extras: dict = {}


def _normalise(text: str) -> str:
    """NFKC normalise, lowercase, strip fillers."""
    text = unicodedata.normalize("NFKC", text)
    text = text.lower()
    text = _FILLER_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _phonetic_form(text: str, *, name_lookup: bool = False) -> str:
    """Transliterate Indic words and fold common phonetic spellings for lookup."""
    words: list[str] = []
    for token in unicodedata.normalize("NFKC", text).lower().split():
        scheme = next(
            (scheme for low, high, scheme in _SCRIPT_SCHEMES
             if any(low <= ord(char) <= high for char in token)),
            None,
        )
        if scheme is not None:
            try:
                token = transliterate(token, scheme, IAST).lower()
            except Exception:
                pass
        if name_lookup and scheme in (DEVANAGARI, GURMUKHI):
            # Academic transliteration preserves inherent Hindi schwas,
            # while place databases often use colloquial spellings. Drop a
            # schwa after a long vowel when
            # it sits before another consonant, retaining the original-script
            # query as a separate lookup form.
            token = re.sub(
                r"([āīū])([bcdfghjklmnpqrstvwxyz])a(?=[bcdfghjklmnpqrstvwxyz])",
                r"\1\2",
                token,
            )
        token = token.replace("aॉ", "o")
        token = token.replace("ph", "f").replace("ṃ", "n").replace("ṁ", "n")
        token = token.replace("ṭ", "t").replace("ḍ", "d").replace("ṇ", "n")
        token = token.replace("ś", "sh").replace("ṣ", "sh").replace("ñ", "n")
        token = token.replace("ā", "a").replace("ī", "i").replace("ū", "u")
        token = token.replace("ē", "e").replace("ō", "o").replace("è", "e")
        token = "".join(
            char for char in unicodedata.normalize("NFKD", token)
            if not unicodedata.combining(char)
        )
        token = re.sub(r"[^\w'-]+", "", token, flags=re.UNICODE)
        token = _PHONETIC_WORDS.get(token, token)
        if token:
            words.append(token)
    return " ".join(words)


def _infer_phonetic_category(text: str) -> Optional[str]:
    query_tokens = set(_phonetic_form(text).split())
    if not query_tokens:
        return None
    for category, config in CATEGORY_LEXICON.items():
        for keyword in config.get("keywords", []):
            if query_tokens.intersection(_phonetic_form(str(keyword)).split()):
                return category
    return None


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
    return max(matches, default=(0, None))[1] or _infer_phonetic_category(text)


def _strip_word(text: str, word: str) -> str:
    """Strip whole word (ASCII or Unicode) safely."""
    pattern = r"(?<!\w)" + re.escape(word) + r"(?!\w)"
    return re.sub(pattern, " ", text, flags=re.IGNORECASE | re.UNICODE)


def _name_query_without_categories(text: str, category: Optional[str]) -> str:
    """Remove the inferred category while retaining other name-detail words."""
    config = CATEGORY_LEXICON.get(category or "", {})
    keywords = sorted(config.get("keywords", []), key=len, reverse=True)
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
    result.append(("front_or_opposite", "in front", "pre"))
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
    text = re.sub(r"^(?:in|at|on|near|of|the|a|an|ke|ki|ka|के|की|का)\s+", "", text, flags=re.IGNORECASE | re.UNICODE)
    text = re.sub(r"\s+(?:ke|ki|ka|wali|wale|gali|mein|के|की|का|च्या|चा|ची)$", "", text, flags=re.IGNORECASE | re.UNICODE)
    # Remove Marathi genitive suffix if trailing directly (e.g. शाळेच्या -> शाळे)
    text = re.sub(r"च्या$", "", text)
    return re.sub(r"\s+", " ", text).strip(" ,.-")


_AREA_BLOCKERS = {
    "ke", "ki", "ka", "wali", "wale", "wala", "bagal", "gali", "pass", "paas", "beech", "andar",
    "baad", "saamne", "samne", "peeche", "pichhe", "upar", "neeche", "front", "back", "side",
    "के", "की", "का", "बगल", "गली", "पास", "अंदर", "सामने", "पीछे",
}
_AREA_HI_RE = re.compile(
    r"(?:^|,)\s*((?:[^\s,]+\s+){0,2}[^\s,]+)\s+(?:mein|में|मध्ये|madhye)(?=\s|,|$)\s*,?",
    re.IGNORECASE | re.UNICODE,
)
_AREA_EN_RE = re.compile(
    r"\s+(?:in|at)\s+((?!front\b|the\s+front\b|back\b|middle\b)[a-z0-9][\w'-]*(?:\s+[a-z0-9][\w'-]*){0,3})\s*(?=,|$)",
    re.IGNORECASE,
)


def _extract_area(norm: str) -> tuple[Optional[str], str]:
    """Pull a locality clause ("Andheri mein", "in BHEL Ward") out of the utterance.

    The locality is used to centre the search when there is no GPS; it must not
    stay inside a landmark's name query, where it would break name matching.
    """
    m = _AREA_HI_RE.search(norm)
    if m:
        words = m.group(1).split()
        if not any(w.lower() in _AREA_BLOCKERS for w in words) and not (
            len(words) == 1 and words[0].lower() in _NON_AREA_WORDS
        ):
            rest = (norm[:m.start()] + ("," if m.start() > 0 else "") + norm[m.end():]).strip(" ,")
            if rest:
                return m.group(1).strip().lower(), rest
    m = _AREA_EN_RE.search(norm)
    if m and m.start() > 0:
        words = m.group(1).split()
        if not any(w.lower() in _AREA_BLOCKERS for w in words):
            rest = (norm[:m.start()] + norm[m.end():]).strip(" ,")
            if rest:
                return m.group(1).strip().lower(), rest
    return None, norm


def parse_transcript(transcript: str, lang: str = "hi") -> List[dict]:
    """
    Parse a spoken address transcript into structured landmark objects.
    Returns a list of dicts matching ParsedLandmark schema.
    """
    clause_area, norm = _extract_area(_normalise(transcript))
    return _parse_landmarks(norm, lang, clause_area)


def _parse_landmarks(norm: str, lang: str, clause_area: Optional[str]) -> List[dict]:
    # Extract area hints without treating spatial markers such as "bagal mein" as places.
    area_hint = clause_area
    for m in ([] if area_hint else re.finditer(r"(\w+)\s+mein\b", norm, re.IGNORECASE | re.UNICODE)):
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
                name_query=_name_query_without_categories(cleaned, category) or None,
                name_query_latin=_phonetic_form(
                    _name_query_without_categories(cleaned, category) or cleaned,
                    name_lookup=True,
                ) or None,
                hints=hints,
                extras=extras,
            )
            landmarks.append(lm.model_dump())
            matched = True
            break

        if not matched:
            # The ASR often writes borrowed English words in an Indic script.
            # Match relations in a phonetic view, then recover the original
            # words so display and geocoder lookup retain the user's spelling.
            phonetic_segment = _phonetic_form(segment)
            original_words = segment.split()
            phonetic_words = phonetic_segment.split()
            for relation, marker, position in all_markers:
                phonetic_marker = _phonetic_form(marker)
                if not phonetic_marker or phonetic_marker not in phonetic_segment:
                    continue
                marker_at = phonetic_segment.find(phonetic_marker)
                marker_end = marker_at + len(phonetic_marker)
                if len(original_words) == len(phonetic_words):
                    start_word = len(phonetic_segment[:marker_at].split())
                    end_word = len(phonetic_segment[:marker_end].split())
                    lm_text = " ".join(
                        original_words[end_word:] if position == "pre"
                        else original_words[:start_word]
                    )
                    remainder = " ".join(
                        original_words[:start_word] if position == "pre"
                        else original_words[end_word:]
                    )
                else:
                    lm_text = (
                        phonetic_segment[marker_end:].strip()
                        if position == "pre"
                        else phonetic_segment[:marker_at].strip()
                    )
                    remainder = ""
                lm_text = _clean_landmark_text(lm_text)
                if not lm_text:
                    continue
                extras_lm, lm_text = _extract_extras(lm_text)
                extras_rem, _ = _extract_extras(remainder)
                hints, lm_text = _extract_hints(lm_text)
                category = (
                    _infer_category(lm_text)
                    or _infer_phonetic_category(lm_text)
                    or _infer_category(segment)
                    or _infer_phonetic_category(segment)
                )
                cleaned = _clean_landmark_text(lm_text)
                if not cleaned:
                    continue
                name_query = _name_query_without_categories(cleaned, category) or None
                landmarks.append(ParsedLandmark(
                    text=name_query or cleaned,
                    relation=relation,
                    category=category,
                    name_query=name_query,
                    name_query_latin=_phonetic_form(name_query or cleaned, name_lookup=True) or None,
                    hints=hints,
                    extras={**extras_lm, **extras_rem},
                ).model_dump())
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
            category = category or _infer_phonetic_category(seg_clean)
            landmarks.append(ParsedLandmark(
                text=seg_clean,
                relation="near",
                category=category,
                name_query=_name_query_without_categories(seg_clean, category) or None,
                name_query_latin=_phonetic_form(
                    _name_query_without_categories(seg_clean, category) or seg_clean,
                    name_lookup=True,
                ) or None,
                hints=hints,
                extras=extras,
            ).model_dump())

    return landmarks
