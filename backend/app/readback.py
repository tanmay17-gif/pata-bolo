"""
Pata Bolo – Read-back text builder.
Builds a short spoken confirmation (<12 words) in the user's language.
For Hindi, produces Devanagari (for TTS) and Roman Hinglish (for dual display).
"""
from __future__ import annotations

_TEMPLATES = {
    "hi": {
        "front_or_opposite": "{lm} के सामने",
        "opposite": "{lm} के सामने",
        "behind": "{lm} के पीछे",
        "near": "{lm} के पास",
        "above": "{lm} के ऊपर",
        "below": "{lm} के नीचे",
        "inside": "{lm} के अंदर",
        "after": "{lm} के बाद",
    },
    "hi_roman": {
        "front_or_opposite": "{lm} ke saamne",
        "opposite": "{lm} ke bilkul saamne",
        "behind": "{lm} ke peeche",
        "near": "{lm} ke paas",
        "above": "{lm} ke upar",
        "below": "{lm} ke neeche",
        "inside": "{lm} ke andar",
        "after": "{lm} ke baad",
    },
    "en": {
        "front_or_opposite": "in front of {lm}",
        "opposite": "opposite {lm}",
        "behind": "behind {lm}",
        "near": "near {lm}",
        "above": "above {lm}",
        "below": "below {lm}",
        "inside": "inside {lm}",
        "after": "after {lm}",
    },
    "mr": {
        "front_or_opposite": "{lm} समोर",
        "opposite": "{lm} समोर",
        "behind": "{lm} मागे",
        "near": "{lm} जवळ",
        "above": "{lm} वर",
        "below": "{lm} खाली",
        "inside": "{lm} आत",
        "after": "{lm} नंतर",
    },
    "ta": {
        "front_or_opposite": "{lm} எதிரில்",
        "opposite": "{lm} எதிரில்",
        "behind": "{lm} பின்னால்",
        "near": "{lm} பக்கத்தில்",
        "above": "{lm} மேலே",
        "below": "{lm} கீழே",
        "inside": "{lm} உள்ளே",
        "after": "{lm} கடந்து",
    },
}

_CONFIRMATION_SUFFIX = {
    "hi": ", सही है?",
    "hi_roman": ", sahi hai?",
    "en": " — is that right?",
    "mr": ", बरोबर आहे का?",
    "ta": ", சரியா?",
}


def build_readback(matched_landmarks: list[dict], lang: str) -> str:
    """Build a short read-back sentence (<12 words) from matched landmarks."""
    templates = _TEMPLATES.get(lang, _TEMPLATES["hi"])
    suffix = _CONFIRMATION_SUFFIX.get(lang, ", सही है?")

    parts = []
    for ml in matched_landmarks[:2]:
        best = ml.get("best")
        lm = ml.get("landmark", {})
        if not best:
            continue
        relation = lm.get("relation", "near")
        name = best.get("name", lm.get("text", ""))
        tmpl = templates.get(relation, templates.get("near", "{lm}"))
        parts.append(tmpl.format(lm=name))

    if not parts:
        return {
            "hi": "जगह नहीं मिली।",
            "en": "Location not found.",
            "mr": "जागा सापडली नाही.",
            "ta": "இடம் கிடைக்கவில்லை.",
        }.get(lang, "Location not found.")

    return ", ".join(parts) + suffix


def build_readback_roman(matched_landmarks: list[dict], lang: str) -> str | None:
    """Return Roman Hinglish display text when lang == 'hi'."""
    if lang != "hi":
        return None
    templates = _TEMPLATES["hi_roman"]
    parts = []
    for ml in matched_landmarks[:2]:
        best = ml.get("best")
        lm = ml.get("landmark", {})
        if not best:
            continue
        relation = lm.get("relation", "near")
        name = best.get("name", lm.get("text", ""))
        tmpl = templates.get(relation, templates["near"])
        parts.append(tmpl.format(lm=name))
    if not parts:
        return "Jagah nahi mili."
    return ", ".join(parts) + _CONFIRMATION_SUFFIX["hi_roman"]
