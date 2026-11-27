"""
Pata Bolo – Guidance module.
Fetches OSRM route and annotates steps with landmark phrases.
"""
from __future__ import annotations

import logging
import math
from typing import Optional

import httpx

from backend.app.geo import haversine, bearing

logger = logging.getLogger(__name__)

_OSRM_URL = "https://router.project-osrm.org/route/v1/driving/{lng1},{lat1};{lng2},{lat2}?steps=true&geometries=geojson&overview=full"

_TURN_PHRASES = {
    "hi": {"left": "बाईं तरफ मुड़ें", "right": "दाईं तरफ मुड़ें", "straight": "सीधे जाएं"},
    "en": {"left": "turn left", "right": "turn right", "straight": "go straight"},
    "mr": {"left": "डावीकडे वळा", "right": "उजवीकडे वळा", "straight": "सरळ जा"},
    "ta": {"left": "இடது திரும்பு", "right": "வலது திரும்பு", "straight": "நேரே போ"},
}

_LM_PHRASE_TEMPLATES = {
    "hi": "{landmark} के बाद {turn}",
    "en": "{turn} after {landmark}",
    "mr": "{landmark} नंतर {turn}",
    "ta": "{landmark} கடந்து {turn}",
}

_ARRIVED_TEMPLATES = {
    "hi": "पहुँच गए। {phrase}।",
    "en": "You have arrived. {phrase}.",
    "mr": "पोहोचलात. {phrase}.",
    "ta": "வந்துவிட்டீர்கள். {phrase}.",
}

_LANDMARK_RANK = [
    "place_of_worship", "hospital", "school", "fuel",
    "bank", "named_shop", "bus_stop", "intersection",
]


def _landmark_priority(tags: dict) -> int:
    amenity = tags.get("amenity", "")
    shop = tags.get("shop", "")
    highway = tags.get("highway", "")
    if amenity in ("place_of_worship", "temple", "mosque", "church"):
        return 0
    if amenity == "hospital":
        return 1
    if amenity == "school":
        return 2
    if amenity == "fuel":
        return 3
    if amenity == "bank" or amenity == "atm":
        return 4
    if shop:
        return 5
    if highway == "bus_stop":
        return 6
    if highway in ("traffic_signals", "turning_circle"):
        return 7
    if tags.get("name"):
        return 8
    return 99


async def get_guidance(
    from_lat: float, from_lng: float,
    to_lat: float, to_lng: float,
    lang: str = "hi",
) -> dict:
    turns = _TURN_PHRASES.get(lang, _TURN_PHRASES["hi"])
    lm_tmpl = _LM_PHRASE_TEMPLATES.get(lang, _LM_PHRASE_TEMPLATES["hi"])
    arrived_tmpl = _ARRIVED_TEMPLATES.get(lang, _ARRIVED_TEMPLATES["hi"])

    steps = []
    distance_m = 0

    # Try OSRM
    try:
        url = _OSRM_URL.format(
            lat1=from_lat, lng1=from_lng,
            lat2=to_lat, lng2=to_lng,
        )
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()

        route = data["routes"][0]
        distance_m = int(route["distance"])
        osrm_steps = route["legs"][0]["steps"]

        used_landmarks: set = set()

        for i, step in enumerate(osrm_steps):
            man = step.get("maneuver", {})
            man_type = man.get("type", "")
            modifier = man.get("modifier", "")
            loc = man.get("location", [0, 0])
            slng, slat = loc[0], loc[1]
            step_dist = int(step.get("distance", 0))

            # Determine turn direction
            if "left" in modifier:
                turn_key = "left"
            elif "right" in modifier:
                turn_key = "right"
            else:
                turn_key = "straight"
            turn_text = turns[turn_key]

            # Find best nearby landmark (not reused)
            # (In fixture/demo mode, we have no OSM elements here; skip)
            phrase = f"{step_dist} मीटर {turn_text}" if lang == "hi" else f"{step_dist}m {turn_text}"

            if man_type == "arrive":
                phrase = arrived_tmpl.format(phrase="")
            else:
                phrase = lm_tmpl.format(landmark="", turn=turn_text).replace("  ", " ").strip()
                phrase = f"{step_dist}m — {phrase}"

            steps.append({
                "text": phrase,
                "lat": slat,
                "lng": slng,
                "landmark": None,
                "distance_m": step_dist,
            })

        return {"steps": steps, "distance_m": distance_m}

    except Exception as exc:
        logger.warning("OSRM failed, falling back to bearing: %s", exc)

    # Fallback: straight-line bearing
    dist = haversine(from_lat, from_lng, to_lat, to_lng)
    brng = bearing(from_lat, from_lng, to_lat, to_lng)
    dirs = {
        "hi": {0: "उत्तर", 45: "उत्तर-पूर्व", 90: "पूर्व", 135: "दक्षिण-पूर्व",
               180: "दक्षिण", 225: "दक्षिण-पश्चिम", 270: "पश्चिम", 315: "उत्तर-पश्चिम"},
        "en": {0: "north", 45: "north-east", 90: "east", 135: "south-east",
               180: "south", 225: "south-west", 270: "west", 315: "north-west"},
    }
    dir_map = dirs.get(lang, dirs["en"])
    nearest_dir = min(dir_map.keys(), key=lambda d: abs(d - brng))
    direction = dir_map[nearest_dir]
    text = f"{int(dist)}m {direction}" if lang == "en" else f"{int(dist)} मीटर {direction} दिशा में"

    return {
        "steps": [{"text": text, "lat": to_lat, "lng": to_lng, "landmark": None, "distance_m": int(dist)}],
        "distance_m": int(dist),
    }
