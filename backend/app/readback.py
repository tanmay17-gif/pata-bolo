"""
Pata Bolo – Read-back text builder.
Builds a short spoken confirmation in the user's language.
"""
from __future__ import annotations

_TEMPLATES = {
    "hi": {
        "front_or_opposite": "{lm} के सामने",
        "opposite": "{lm} के बिल्कुल सामने",
        "behind": "{lm} के पीछे",
        "near": "{lm} के पास",
        "above": "{lm} के ऊपर",
        "below": "{lm} के नीचे",
        "inside": "{lm} के अंदर",
        "after": "{lm} के बाद",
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
        "behind": "{lm} मागे",
        "near": "{lm} जवळ",
        "above": "{lm} वर",
        "below": "{lm} खाली",
        "inside": "{lm} आत",
        "after": "{lm} नंतर",
    },
    "ta": {
        "front_or_opposite": "{lm} எதிரில்",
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
    "en": " — is that right?",
    "mr": ", बरोबर आहे का?",
    "ta": ", சரியா?",
}


def build_readback(matched_landmarks: list[dict], lang: str) -> str:
    """Build a short read-back sentence from matched landmarks."""
    templates = _TEMPLATES.get(lang, _TEMPLATES["hi"])
    suffix = _CONFIRMATION_SUFFIX.get(lang, ", sahi hai?")

    parts = []
    for ml in matched_landmarks:
        best = ml.get("best")
        lm = ml.get("landmark", {})
        if not best:
            continue
        relation = lm.get("relation", "near")
        name = best.get("name", lm.get("text", ""))
        tmpl = templates.get(relation, templates.get("near", "{lm} ke paas"))
        parts.append(tmpl.format(lm=name))

    if not parts:
        return "Jagah nahi mili."

    text = ", ".join(parts) + suffix
    return text
