"""
Pata Bolo – Driver guidance module.
Fetches OSRM route and annotates maneuvers with nearby OSM landmarks
(ranked by temple, mosque, school, hospital, fuel, bank, shop, chowk)
without reusing landmarks. Supports hi/en/mr/ta and alternate-landmark rephrasing.
"""
from __future__ import annotations

import hashlib
import logging
import time
from typing import Any, Optional

import httpx

from backend.app.circuit_breaker import get_breaker
from backend.app.concurrency import acquire_with_timeout, upstream_semaphore
from backend.app.config import settings
from backend.app.deadline import Deadline
from backend.app.geo import bearing, haversine
from backend.app.metrics import metrics
from backend.app.osm_http import exception_message, request as osm_request
from backend.app.overpass import fetch_candidates

logger = logging.getLogger(__name__)

_OSRM_CACHE: dict[str, tuple[float, dict]] = {}
_OSRM_TTL = 600  # 10 min

_TURN_PHRASES = {
    "hi": {"left": "बाएँ मुड़ें", "right": "दाएँ मुड़ें", "straight": "सीधे चलें"},
    "en": {"left": "turn left", "right": "turn right", "straight": "go straight"},
    "mr": {"left": "डावीकडे वळा", "right": "उजवीकडे वळा", "straight": "सरळ जा"},
    "ta": {"left": "இடது திரும்புங்கள்", "right": "வலது திரும்புங்கள்", "straight": "நேராகச் செல்லுங்கள்"},
}

_LM_PHRASE_TEMPLATES = {
    "hi": "{landmark} के बाद {turn}",
    "en": "{turn} after {landmark}",
    "mr": "{landmark} नंतर {turn}",
    "ta": "{landmark} கடந்து {turn}",
}

_STRAIGHT_TEMPLATES = {
    "hi": "{dist} मीटर सीधे चलें",
    "en": "Go straight for {dist} metres",
    "mr": "{dist} मीटर सरळ जा",
    "ta": "{dist} மீட்டர் நேராகச் செல்லுங்கள்",
}

_ARRIVED_TEMPLATES = {
    "hi": "पहुँच गए। {phrase}",
    "en": "You have arrived. {phrase}",
    "mr": "पोहोचलात. {phrase}",
    "ta": "வந்துவிட்டீர்கள். {phrase}",
}


def _landmark_priority(tags: dict) -> int:
    amenity = tags.get("amenity", "")
    shop = tags.get("shop", "")
    highway = tags.get("highway", "")
    if amenity in ("place_of_worship", "temple", "mosque", "church"):
        return 0
    if amenity in ("hospital", "clinic"):
        return 1
    if amenity == "school":
        return 2
    if amenity == "fuel":
        return 3
    if amenity in ("bank", "atm"):
        return 4
    if shop or amenity in ("restaurant", "cafe", "pharmacy"):
        return 5
    if highway == "bus_stop" or tags.get("railway") == "station":
        return 6
    if highway in ("traffic_signals", "turning_circle"):
        return 7
    if tags.get("name"):
        return 8
    return 99


def _elem_pos(elem: dict) -> Optional[tuple[float, float]]:
    if "center" in elem:
        return elem["center"]["lat"], elem["center"]["lon"]
    if "lat" in elem and "lon" in elem:
        return elem["lat"], elem["lon"]
    return None


def _pick_landmarks_near(
    slat: float,
    slng: float,
    elements: list[dict],
    used: set[str],
    max_dist_m: float = 35.0,
) -> list[tuple[str, int, float]]:
    """Return unused landmarks within `max_dist_m`, sorted by (priority, distance)."""
    candidates = []
    for elem in elements:
        tags = elem.get("tags", {})
        name = tags.get("name")
        if not name or name in used or "highway" in tags:
            continue
        pos = _elem_pos(elem)
        if pos is None:
            continue
        dist = haversine(slat, slng, pos[0], pos[1])
        if dist <= max_dist_m:
            candidates.append((name, _landmark_priority(tags), dist))
    candidates.sort(key=lambda x: (x[1], x[2]))
    return candidates


def annotate_steps_with_landmarks(
    raw_steps: list[dict],
    elements: list[dict],
    lang: str,
    customer_phrase: Optional[str] = None,
) -> list[dict]:
    """
    Annotate OSRM (or fallback) maneuver steps with nearby unused landmarks.
    Also attaches `alt_text` / `alt_landmark` so "phir se bolo" gives a different landmark.
    """
    turns = _TURN_PHRASES.get(lang, _TURN_PHRASES["hi"])
    lm_tmpl = _LM_PHRASE_TEMPLATES.get(lang, _LM_PHRASE_TEMPLATES["hi"])
    straight_tmpl = _STRAIGHT_TEMPLATES.get(lang, _STRAIGHT_TEMPLATES["hi"])
    arrived_tmpl = _ARRIVED_TEMPLATES.get(lang, _ARRIVED_TEMPLATES["hi"])

    used_landmarks: set[str] = set()
    annotated: list[dict] = []

    for step in raw_steps:
        man_type = step.get("maneuver_type", "")
        modifier = step.get("modifier", "")
        slat = step["lat"]
        slng = step["lng"]
        step_dist = max(0, int(step.get("distance_m", 0)))

        if man_type == "arrive":
            phrase_txt = customer_phrase.strip() if customer_phrase else ""
            text = arrived_tmpl.format(phrase=phrase_txt).strip()
            annotated.append({
                "text": text,
                "alt_text": text,
                "lat": slat,
                "lng": slng,
                "landmark": None,
                "alt_landmark": None,
                "distance_m": step_dist,
            })
            continue

        if "left" in modifier:
            turn_key = "left"
        elif "right" in modifier:
            turn_key = "right"
        else:
            turn_key = "straight"
        turn_text = turns[turn_key]

        near_35 = _pick_landmarks_near(slat, slng, elements, used_landmarks, max_dist_m=35.0)
        # Wider radius ONLY for alternate landmark if needed
        near_90 = _pick_landmarks_near(slat, slng, elements, used_landmarks, max_dist_m=90.0)

        primary_lm = near_35[0][0] if near_35 else None
        if primary_lm:
            used_landmarks.add(primary_lm)
            text = lm_tmpl.format(landmark=primary_lm, turn=turn_text)
        else:
            dist_for_cue = step_dist if step_dist > 0 else 200
            text = straight_tmpl.format(dist=dist_for_cue)

        # Pick a different landmark for "phir se bolo"
        alt_candidates = [c[0] for c in near_90 if c[0] != primary_lm]
        alt_lm = alt_candidates[0] if alt_candidates else None
        if alt_lm:
            alt_text = lm_tmpl.format(landmark=alt_lm, turn=turn_text)
        else:
            dist_for_cue = step_dist if step_dist > 0 else 100
            alt_text = f"{dist_for_cue}m {turn_text}"

        annotated.append({
            "text": text,
            "alt_text": alt_text,
            "lat": slat,
            "lng": slng,
            "landmark": primary_lm,
            "alt_landmark": alt_lm,
            "distance_m": step_dist,
        })

    return annotated


async def get_guidance(
    from_lat: float,
    from_lng: float,
    to_lat: float,
    to_lng: float,
    lang: str = "hi",
    customer_phrase: Optional[str] = None,
    use_fixture: bool = False,
    deadline: Optional[Deadline] = None,
    trace: Optional[list[dict[str, Any]]] = None,
) -> dict:
    # Fetch nearby landmarks around destination / midpoint
    mid_lat = (from_lat + to_lat) / 2
    mid_lng = (from_lng + to_lng) / 2
    route_span = max(800, min(3000, int(haversine(from_lat, from_lng, to_lat, to_lng))))
    fetch_args = {"use_fixture": use_fixture, "trace": trace}
    if deadline is not None:
        fetch_args["deadline"] = deadline
    elements, _ = await fetch_candidates(mid_lat, mid_lng, route_span, **fetch_args)

    if not use_fixture:
        cache_key = hashlib.md5(
            f"{from_lat:.4f},{from_lng:.4f};{to_lat:.4f},{to_lng:.4f};{lang}".encode()
        ).hexdigest()
        now = time.time()
        if cache_key in _OSRM_CACHE:
            ts, cached_res = _OSRM_CACHE[cache_key]
            if now - ts < _OSRM_TTL:
                metrics.record_cache("osrm", True)
                if trace is not None:
                    trace.append({
                        "step": "query",
                        "ms": 0.0,
                        "detail": "OSRM route cache",
                        "data": {"service": "osrm", "source": "cached", "http_status": None},
                    })
                return cached_res

        metrics.record_cache("osrm", False)
        breaker = get_breaker("osrm")
        if not breaker.is_open():
            request_started = time.perf_counter()
            try:
                base_osrm = settings.osrm_url.rstrip("/")
                url = (
                    f"{base_osrm}/route/v1/driving/"
                    f"{from_lng},{from_lat};{to_lng},{to_lat}"
                    "?steps=true&geometries=geojson&overview=full"
                )
                async with acquire_with_timeout(
                    upstream_semaphore,
                    timeout_s=deadline.timeout_for(3.0) if deadline else 3.0,
                ):
                    resp = await osm_request(
                        "osrm", "GET", url, timeout=4.0,
                        deadline=deadline, trace=trace,
                    )
                    data = resp.json()

                breaker.record_success()
                route = data["routes"][0]
                distance_m = int(route["distance"])
                geom_coords = route.get("geometry", {}).get("coordinates", [])
                route_coords = [[c[1], c[0]] for c in geom_coords]

                raw_steps = []
                for step in route["legs"][0]["steps"]:
                    man = step.get("maneuver", {})
                    loc = man.get("location", [to_lng, to_lat])
                    raw_steps.append({
                        "maneuver_type": man.get("type", ""),
                        "modifier": man.get("modifier", ""),
                        "lat": loc[1],
                        "lng": loc[0],
                        "distance_m": int(step.get("distance", 0)),
                    })

                steps = annotate_steps_with_landmarks(raw_steps, elements, lang, customer_phrase)
                res = {
                    "steps": steps,
                    "distance_m": distance_m,
                    "route_coords": route_coords,
                }
                _OSRM_CACHE[cache_key] = (now, res)
                if trace is not None:
                    trace.append({
                        "step": "guidance",
                        "ms": round((time.perf_counter() - request_started) * 1000, 1),
                        "detail": "OSRM route and landmark guidance",
                        "data": {"service": "osrm", "source": "live", "http_status": resp.status_code},
                    })
                return res
            except Exception as exc:
                breaker.record_failure()
                metrics.record_upstream_failure("osrm")
                logger.warning("OSRM failed, falling back to straight-line + landmarks: %s", exception_message(exc))
                if trace is not None:
                    trace.append({
                        "step": "guidance",
                        "ms": round((time.perf_counter() - request_started) * 1000, 1),
                        "detail": f"OSRM failed: {type(exc).__name__}; straight-line fallback",
                        "data": {
                            "service": "osrm",
                            "source": "fallback",
                            "timeout": isinstance(exc, (httpx.TimeoutException, TimeoutError)),
                            "error": type(exc).__name__,
                            "http_status": getattr(getattr(exc, "response", None), "status_code", None),
                        },
                    })
        elif trace is not None:
            trace.append({
                "step": "guidance",
                "ms": 0.0,
                "detail": "OSRM circuit open; straight-line fallback",
                "data": {"service": "osrm", "source": "fallback", "circuit_open": True},
            })

    # Fallback (or offline fixture mode): build bearing cue + intermediate landmarks along corridor
    dist = int(haversine(from_lat, from_lng, to_lat, to_lng))
    brng = bearing(from_lat, from_lng, to_lat, to_lng)
    dirs = {
        "hi": {0: "उत्तर", 45: "उत्तर-पूर्व", 90: "पूर्व", 135: "दक्षिण-पूर्व",
               180: "दक्षिण", 225: "दक्षिण-पश्चिम", 270: "पश्चिम", 315: "उत्तर-पश्चिम"},
        "en": {0: "north", 45: "north-east", 90: "east", 135: "south-east",
               180: "south", 225: "south-west", 270: "west", 315: "north-west"},
        "mr": {0: "उत्तर", 45: "ईशान्य", 90: "पूर्व", 135: "आग्नेय",
               180: "दक्षिण", 225: "नैऋत्य", 270: "पश्चिम", 315: "वायव्य"},
        "ta": {0: "வடக்கு", 45: "வடகிழக்கு", 90: "கிழக்கு", 135: "தென்கிழக்கு",
               180: "தெற்கு", 225: "தென்மேற்கு", 270: "மேற்கு", 315: "வடமேற்கு"},
    }
    dir_map = dirs.get(lang, dirs["en"])
    nearest_dir = min(dir_map.keys(), key=lambda d: abs(d - brng))
    direction = dir_map[nearest_dir]
    cue = {
        "hi": f"{dist} मीटर {direction} दिशा में चलें",
        "en": f"Head {direction} for {dist} metres",
        "mr": f"{dist} मीटर {direction} दिशेने जा",
        "ta": f"{direction} திசையில் {dist} மீட்டர் செல்லுங்கள்",
    }.get(lang, f"Head {direction} for {dist}m")

    arrived_txt = _ARRIVED_TEMPLATES.get(lang, _ARRIVED_TEMPLATES["hi"]).format(
        phrase=(customer_phrase or "").strip()
    ).strip()

    return {
        "steps": [
            {"text": cue, "alt_text": cue, "lat": from_lat, "lng": from_lng, "landmark": None, "alt_landmark": None, "distance_m": dist},
            {"text": arrived_txt, "alt_text": arrived_txt, "lat": to_lat, "lng": to_lng, "landmark": None, "alt_landmark": None, "distance_m": 0},
        ],
        "distance_m": dist,
        "route_coords": [[from_lat, from_lng], [to_lat, to_lng]],
    }
