"""
Pata Bolo – Resolver: parsed landmarks → pin + DIGIPIN.

Steps:
1. Fetch Overpass candidates
2. Fuzzy-match each landmark to candidates
3. Compute geometry constraint points
4. Find weighted mean pin and residual
5. Build DIGIPIN and read-back text
6. Handle disambiguation, no-match, teach mode
"""
from __future__ import annotations

import logging
import math
import unicodedata
from itertools import product
from typing import Optional

from rapidfuzz import fuzz
from indic_transliteration.sanscript import transliterate, DEVANAGARI, IAST

from backend.app.overpass import fetch_candidates
from backend.app.geo import (
    haversine, nearest_road_point, constraint_point,
    weighted_mean_point, compute_residual,
)
from backend.app.digipin_util import encode_digipin, format_digipin
from backend.app.memory import get_aliases_near
from backend.app.readback import build_readback

logger = logging.getLogger(__name__)

# Category → OSM tags mapping for filtering candidates
_CATEGORY_TAGS = {
    "place_of_worship": {"amenity": "place_of_worship"},
    "school": {"amenity": "school"},
    "hospital": {"amenity": "hospital"},
    "fuel_station": {"amenity": "fuel"},
    "bank": {"amenity": "bank"},
    "bus_stop": {"public_transport": "stop_position", "highway": "bus_stop"},
    "intersection": {"highway": "traffic_signals"},
    "sweets": {},
    "bakery": {"shop": "bakery"},
    "pharmacy": {"amenity": "pharmacy"},
    "tea_shop": {},
    "grocery": {"shop": "convenience"},
    "paan_shop": {},
}

_HIGHWAY_TYPES = {
    "motorway", "trunk", "primary", "secondary", "tertiary",
    "residential", "service", "unclassified",
}


def _normalise_name(name: str) -> str:
    """Lowercase, NFKC, transliterate Devanagari to Latin for fuzzy matching."""
    name = unicodedata.normalize("NFKC", name).lower().strip()
    # Try transliterating Devanagari → IAST (Latin)
    try:
        name = transliterate(name, DEVANAGARI, IAST)
    except Exception:
        pass
    # Collapse common filler words
    for w in ["the", "shop", "store", "a ", "an "]:
        name = name.replace(w, " ")
    name = " ".join(name.split())
    return name


def _candidate_names(elem: dict) -> list[str]:
    tags = elem.get("tags", {})
    names = []
    for key in ["name", "name:en", "name:hi", "alt_name"]:
        v = tags.get(key)
        if v:
            names.append(v)
    return names


def _candidate_lat_lng(elem: dict) -> Optional[tuple[float, float]]:
    if "center" in elem:
        return elem["center"]["lat"], elem["center"]["lon"]
    if "lat" in elem and "lon" in elem:
        return elem["lat"], elem["lon"]
    return None


def _fuzzy_score(query: str, candidate_names: list[str]) -> float:
    q = _normalise_name(query)
    best = 0.0
    for name in candidate_names:
        n = _normalise_name(name)
        s1 = fuzz.token_set_ratio(q, n) / 100.0
        s2 = fuzz.partial_ratio(q, n) / 100.0
        best = max(best, (s1 + s2) / 2)
    return best


def _road_nodes(elements: list[dict]) -> list[tuple[float, float]]:
    nodes = []
    for elem in elements:
        if elem.get("type") == "way":
            tags = elem.get("tags", {})
            if tags.get("highway") in _HIGHWAY_TYPES:
                for nd in elem.get("geometry", []):
                    nodes.append((nd["lat"], nd["lon"]))
    return nodes


async def resolve_location(
    parsed: list[dict],
    gps: Optional[dict],
    lang: str,
    whisper: bool,
    area_hint: Optional[str],
    use_fixture: bool,
) -> dict:
    if not parsed and not gps:
        return _no_match_response(lang, reason="empty")

    lat = gps["lat"] if gps else None
    lng = gps["lng"] if gps else None
    acc = gps.get("acc", 50.0) if gps else 50.0
    radius = 3000 if acc and acc > 100 else 1500

    # Fetch candidates
    if lat is not None:
        elements, overpass_source = await fetch_candidates(lat, lng, radius, use_fixture)
    else:
        elements, overpass_source = [], "fixture" if use_fixture else "none"

    road_nodes = _road_nodes(elements)

    # Named candidates (exclude roads)
    named = [
        e for e in elements
        if e.get("tags", {}).get("name") and e.get("type") in ("node", "way", "relation")
        and "highway" not in e.get("tags", {})
    ]

    # Memory aliases
    mem_aliases = []
    if lat is not None:
        mem_aliases = await get_aliases_near(lat, lng, radius)

    # Match each parsed landmark to candidates
    matched_landmarks = []
    for lm in parsed:
        query = lm["text"]
        category = lm.get("category")
        relation = lm["relation"]
        hints = lm.get("hints", {})

        # Score all named candidates
        scored = []
        for elem in named:
            cnames = _candidate_names(elem)
            if not cnames:
                continue
            pos = _candidate_lat_lng(elem)
            if pos is None:
                continue

            score = _fuzzy_score(query, cnames)

            # Category boost
            if category:
                tags = elem.get("tags", {})
                expected = _CATEGORY_TAGS.get(category, {})
                for k, v in expected.items():
                    if tags.get(k) == v:
                        score = min(1.0, score + 0.15)
                        break
                # amenity/shop name match
                amenity = tags.get("amenity", "") + " " + tags.get("shop", "")
                if category.lower() in amenity.lower():
                    score = min(1.0, score + 0.10)

            # GPS nearness prior
            if lat is not None:
                dist = haversine(lat, lng, pos[0], pos[1])
                nearness = math.exp(-dist / 500)
                score = 0.7 * score + 0.3 * nearness

            scored.append({
                "name": cnames[0],
                "lat": pos[0],
                "lng": pos[1],
                "score": score,
                "source": "osm",
                "tags": elem.get("tags", {}),
            })

        # Add memory aliases
        for ma in mem_aliases:
            mscore = _fuzzy_score(query, [ma["alias_raw"]])
            mscore = min(1.0, mscore * ma["score"])
            scored.append({
                "name": ma["alias_raw"],
                "lat": ma["lat"],
                "lng": ma["lng"],
                "score": mscore,
                "source": "memory",
                "tags": {},
            })

        scored.sort(key=lambda x: x["score"], reverse=True)
        top = scored[:5] if scored else []

        # Colour-only match: use category filter only
        if not top and hints.get("color") and category:
            colour_matches = [
                e for e in named
                if e.get("tags", {}).get("amenity") == category or
                   e.get("tags", {}).get("shop") == category
            ]
            if colour_matches and lat is not None:
                colour_matches.sort(
                    key=lambda e: haversine(lat, lng, *(_candidate_lat_lng(e) or (lat, lng)))
                )
                nearest = colour_matches[0]
                pos = _candidate_lat_lng(nearest)
                top = [{
                    "name": nearest.get("tags", {}).get("name", query),
                    "lat": pos[0],
                    "lng": pos[1],
                    "score": 0.5,
                    "source": "category_fallback",
                    "tags": nearest.get("tags", {}),
                }]

        # Check for disambiguation
        if len(top) >= 2 and abs(top[0]["score"] - top[1]["score"]) < 0.08:
            dist_apart = haversine(top[0]["lat"], top[0]["lng"], top[1]["lat"], top[1]["lng"])
            if dist_apart > 100:
                return _disambiguation_response(lm, top[:2], lang)

        best = top[0] if top else None
        matched_landmarks.append({
            "landmark": lm,
            "best": best,
            "top": top[:3],
        })

    # Build constraint points
    constraint_points = []
    constraint_weights = []
    constraint_meta = []

    road_pt = None
    if road_nodes and lat is not None:
        road_pt = nearest_road_point(lat, lng, road_nodes)

    for ml in matched_landmarks:
        best = ml["best"]
        lm = ml["landmark"]
        if best is None:
            continue
        blat, blng = best["lat"], best["lng"]
        road = road_pt if road_pt else (blat, blng)
        cp = constraint_point(blat, blng, road[0], road[1], lm["relation"])
        constraint_points.append(cp)
        constraint_weights.append(best["score"])
        constraint_meta.append({"lat": cp[0], "lng": cp[1], "kind": lm["relation"]})

    # Add GPS prior
    if lat is not None:
        gps_weight = 1.0 / max(acc ** 2, 1.0) * 1e6
        constraint_points.append((lat, lng))
        constraint_weights.append(gps_weight)
    
    if not constraint_points:
        # No matches, no GPS
        return _no_match_response(lang, reason="no_match")

    pin_lat, pin_lng = weighted_mean_point(constraint_points, constraint_weights)
    residual = compute_residual((pin_lat, pin_lng), constraint_points[:-1] if lat else constraint_points, constraint_weights[:-1] if lat else constraint_weights)

    # Confidence score
    n_lm = len([ml for ml in matched_landmarks if ml["best"]])
    mean_match = (
        sum(ml["best"]["score"] for ml in matched_landmarks if ml["best"]) / max(n_lm, 1)
    ) if n_lm else 0.0
    gps_agreement = 1.0 - min(1.0, haversine(lat, lng, pin_lat, pin_lng) / 200) if lat else 0.5
    confidence = (
        0.5 * mean_match
        + 0.25 * (1.0 - min(1.0, residual / 100))
        + 0.15 * min(1.0, n_lm / 2)
        + 0.10 * gps_agreement
    )
    confidence = round(min(1.0, max(0.0, confidence)), 3)

    radius_m = max(10, min(60, int(math.sqrt(residual)) if residual > 0 else 20))

    # DIGIPIN
    try:
        digipin_raw = encode_digipin(pin_lat, pin_lng)
        digipin = format_digipin(digipin_raw)
    except Exception as exc:
        logger.warning("DIGIPIN encode failed: %s", exc)
        digipin = "N/A"

    # Read-back
    readback_text = build_readback(matched_landmarks, lang)

    # Candidates summary
    candidates_out = []
    for ml in matched_landmarks:
        for c in ml["top"]:
            candidates_out.append({
                "name": c["name"],
                "lat": c["lat"],
                "lng": c["lng"],
                "score": round(c["score"], 3),
                "source": c["source"],
            })

    threshold = 0.4 if whisper else 0.5
    status = "ok" if confidence >= threshold else "low_confidence"

    # Teach mode: GPS good but no landmark match
    if n_lm == 0 and lat is not None and acc <= 30:
        status = "teach"
        pin_lat, pin_lng = lat, lng
        try:
            digipin_raw = encode_digipin(pin_lat, pin_lng)
            digipin = format_digipin(digipin_raw)
        except Exception:
            digipin = "N/A"
        radius_m = int(acc)

    return {
        "status": status,
        "pin": {"lat": pin_lat, "lng": pin_lng, "radius_m": radius_m},
        "digipin": digipin,
        "confidence": confidence,
        "parsed": parsed,
        "candidates": candidates_out[:10],
        "constraints": constraint_meta,
        "readback": {"text": readback_text, "lang": lang},
        "overpass_source": overpass_source,
    }


def _no_match_response(lang: str, reason: str = "no_match") -> dict:
    return {
        "status": "no_match",
        "pin": None,
        "digipin": None,
        "confidence": 0.0,
        "parsed": [],
        "candidates": [],
        "constraints": [],
        "readback": {"text": "Koi jagah nahi mili. Ek aur landmark batayein.", "lang": lang},
        "overpass_source": "none",
    }


def _disambiguation_response(lm: dict, top2: list[dict], lang: str) -> dict:
    return {
        "status": "ambiguous",
        "pin": None,
        "digipin": None,
        "confidence": 0.0,
        "parsed": [lm],
        "candidates": top2,
        "constraints": [],
        "readback": {
            "text": f"Do {lm['text']} mile. Pehla ya doosra?",
            "lang": lang,
        },
        "question": {
            "text": f"Do {lm['text']} mile. Kaun sa sahi hai?",
            "options": [
                {"label": f"Pehla: {top2[0]['name']}", "lat": top2[0]["lat"], "lng": top2[0]["lng"]},
                {"label": f"Doosra: {top2[1]['name']}", "lat": top2[1]["lat"], "lng": top2[1]["lng"]},
            ],
        },
        "overpass_source": "none",
    }
