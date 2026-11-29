"""
One spoken question for a landmark the map does not have.

The landmark is already marked from the customer's live location; the answer
("in front", "left", "right", "behind") only refines where.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from backend.app.voice_answers import is_repeat, parse_direction, parse_distance_m, parse_yes_no, tokens

_PRESET = {"front_or_opposite": "front", "opposite": "front", "behind": "behind"}
# The landmark is where the customer stands: nothing to ask.
_HERE = ("above", "below", "inside")
_SELF = re.compile(r"(^|\s)(main|mai|hoon|hun|i am|im|मैं|हूं|हूँ|मी|நான்|இருக்கேன்|இருக்கிறேன்)(\s|$)")
_MARKER = re.compile(
    r"paas|\bpass\b|\bnear\b|saamne|samne|peeche|piche|behind|in front|opposite|bagal|samor|javal|maage|"
    r"पास|सामने|पीछे|बगल|जवळ|समोर|मागे|அருகில்|எதிர|பின்னா|பக்கத்து"
)

_ASK = {
    "hi": "{name} को आपकी लाइव लोकेशन से मार्क कर लिया। वह आपके सामने है, बाएँ या दाएँ?",
    "en": "I marked {name} from your live location. Is it in front of you, on your left, or on your right?",
    "mr": "{name} तुमच्या थेट स्थानावरून मार्क केले. ते समोर आहे, डावीकडे की उजवीकडे?",
    "ta": "{name} ஐ உங்கள் நேரடி இருப்பிடத்திலிருந்து குறித்தேன். அது முன்னால், இடதா, வலதா?",
}
_SAVED = {
    "hi": "ठीक है, {name} {where} सेव कर लिया।", "en": "Done. {name} is saved {where}.",
    "mr": "ठीक आहे, {name} {where} जतन केले.", "ta": "சரி, {name} {where} சேமித்தேன்.",
}
_WHERE = {
    "front": {"hi": "सामने", "en": "in front of you", "mr": "समोर", "ta": "முன்னால்"},
    "left": {"hi": "बाईं तरफ़", "en": "on your left", "mr": "डावीकडे", "ta": "இடதுபுறம்"},
    "right": {"hi": "दाईं तरफ़", "en": "on your right", "mr": "उजवीकडे", "ta": "வலதுபுறம்"},
    "behind": {"hi": "पीछे", "en": "behind you", "mr": "मागे", "ta": "பின்னால்"},
    None: {"hi": "आपके पास", "en": "next to you", "mr": "तुमच्याजवळ", "ta": "உங்கள் அருகில்"},
}
_REMOVED = {
    "hi": "ठीक है, हटा दिया। जगह का नाम फिर से बताइए या नक्शे पर टैप करें।",
    "en": "Removed. Say the place again or tap the map.",
    "mr": "ठीक आहे, काढले. ठिकाण पुन्हा सांगा किंवा नकाशावर टॅप करा.",
    "ta": "நீக்கிவிட்டேன். இடத்தை மீண்டும் சொல்லுங்கள் அல்லது வரைபடத்தைத் தொடுங்கள்.",
}
_SORRY = {"hi": "समझ नहीं आया। ", "en": "Sorry, I did not catch that. ", "mr": "समजलं नाही. ", "ta": "புரியவில்லை. "}


def _pick(table: dict[str, str], lang: str) -> str:
    return table.get(lang, table["en"])


def landmark_name(guide: dict[str, Any]) -> str:
    landmark = guide.get("landmark") or {}
    name = str(landmark.get("text") or landmark.get("name_query") or "")
    return name.title() if name.isascii() else name


def start(landmark: dict[str, Any], heading_deg: Optional[float] = None) -> dict[str, Any]:
    relation = str(landmark.get("relation") or "near")
    return {
        "landmark": dict(landmark), "direction": _PRESET.get(relation), "distance_m": None,
        "heading_deg": heading_deg, "ask": relation not in _HERE, "tries": 0,
    }


def question(guide: dict[str, Any], lang: str, again: bool = False) -> str:
    text = _pick(_ASK, lang).format(name=landmark_name(guide))
    return _pick(_SORRY, lang) + text if again else text


def saved_text(guide: dict[str, Any], lang: str) -> str:
    where = _pick(_WHERE.get(guide.get("direction"), _WHERE[None]), lang)
    return _pick(_SAVED, lang).format(name=landmark_name(guide), where=where)


def removed_text(lang: str) -> str:
    return _pick(_REMOVED, lang)


def _understood(text: str, lang: str) -> bool:
    return any(parser(text, lang) is not None for parser in (parse_direction, parse_yes_no, parse_distance_m))


def is_new_location(text: str, lang: str, has_named_landmark: bool) -> bool:
    """Is the customer describing where they are afresh instead of answering?"""
    spoken = " ".join(tokens(text))
    if not has_named_landmark or not _MARKER.search(spoken):
        return False
    return bool(_SELF.search(spoken)) or not _understood(text, lang)


def advance(guide: dict[str, Any], text: str, lang: str) -> str:
    """
    Apply one answer. Returns: "update" (position changed), "keep" (yes), "drop" (no),
    "again" (ask once more), "give_up" (still unclear: keep what we have).
    """
    if is_repeat(text):
        return "again"
    direction, distance = parse_direction(text, lang), parse_distance_m(text, lang)
    if direction or distance is not None:
        guide["direction"] = direction or guide.get("direction")
        guide["distance_m"] = distance if distance is not None else guide.get("distance_m")
        return "update"
    answer = parse_yes_no(text, lang)
    if answer is not None:
        return "keep" if answer else "drop"
    guide["tries"] += 1
    return "give_up" if guide["tries"] >= 2 else "again"
