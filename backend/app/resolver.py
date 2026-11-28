"""
Pata Bolo – Resolver: parsed landmarks → pin + DIGIPIN.

Steps:
1. Fetch Overpass candidates (or geocode area_hint via Nominatim if no GPS)
2. Fuzzy-match each landmark to candidates (colour-only descriptors match by category)
3. Check for disambiguation (>100m apart within 0.08 score)
4. Generate constraint hypotheses (front_or_opposite → 2 hypotheses) & solve best combo
5. Compute confidence, DIGIPIN, and read-back text
"""
from __future__ import annotations

import logging
import math
import unicodedata
from itertools import product
from typing import Any, Optional

from indic_transliteration.sanscript import DEVANAGARI, IAST, transliterate
from rapidfuzz import fuzz

from backend.app.digipin_util import encode_digipin, format_digipin
from backend.app.geo import (
    compute_residual,
    constraint_hypotheses,
    haversine,
    nearest_road_from_ways,
    weighted_mean_point,
)
from backend.app.memory import get_aliases_near
from backend.app.overpass import fetch_candidates, geocode_area, search_photon
from backend.app.readback import build_readback, build_readback_roman

logger = logging.getLogger(__name__)

# Category → OSM tag checks
_CATEGORY_TAGS: dict[str, list[tuple[str, str]]] = {
    "place_of_worship": [("amenity", "place_of_worship")],
    "school": [("amenity", "school")],
    "hospital": [("amenity", "hospital"), ("amenity", "clinic")],
    "fuel_station": [("amenity", "fuel")],
    "bank": [("amenity", "bank"), ("amenity", "atm")],
    "bus_stop": [
        ("highway", "bus_stop"),
        ("public_transport", "stop_position"),
        ("railway", "station"),
    ],
    "intersection": [("highway", "traffic_signals"), ("highway", "turning_circle")],
    "sweets": [("cuisine", "sweets"), ("shop", "confectionery")],
    "bakery": [("shop", "bakery")],
    "pharmacy": [("amenity", "pharmacy")],
    "tea_shop": [("amenity", "cafe"), ("shop", "tea")],
    "grocery": [("shop", "convenience"), ("shop", "supermarket")],
    "paan_shop": [("shop", "tobacco"), ("shop", "kiosk")],
}

_HIGHWAY_TYPES = {
    "motorway", "trunk", "primary", "secondary", "tertiary",
    "residential", "service", "unclassified",
}

_GENERIC_CATEGORY_WORDS = {
    "mandir", "temple", "kovil", "koil", "masjid", "mosque", "church", "gurudwara",
    "school", "hospital", "petrol pump", "bank", "atm", "station", "bus stand",
    "chowk", "bakery", "medical", "pharmacy", "kirana", "मंदिर", "मस्जिद", "शाळा",
}


_DEVANAGARI_LOANWORDS = {
    "स्वीट्स": "sweets",
    "स्वीट": "sweet",
    "हॉस्पिटल": "hospital",
    "स्कूल": "school",
    "बैंक": "bank",
    "बँक": "bank",
    "मेडिकल": "medical",
    "स्टेशन": "station",
    "पंप": "pump",
    "पेट्रोल": "petrol",
    "बेकरी": "bakery",
    "डोमिनोज": "dominos",
    "डोमिनोज़": "dominos",
    "सुपरमार्केट": "supermarket",
    "फार्मेसी": "pharmacy",
    "चौक": "chowk",
    "मंदिर": "mandir",
}


def _strip_diacritics(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _normalise_name(name: str) -> str:
    """Lowercase, NFKC, transliterate Devanagari to ASCII Latin for fuzzy matching."""
    name = unicodedata.normalize("NFKC", name).lower().strip()
    for dev, lat in _DEVANAGARI_LOANWORDS.items():
        if dev in name:
            name = name.replace(dev, f" {lat} ")
    try:
        name = transliterate(name, DEVANAGARI, IAST)
    except Exception:
        pass
    name = _strip_diacritics(name).lower()
    # Collapse common Indian spelling / vowel variants
    for src, dst in [("ee", "i"), ("oo", "u"), ("aa", "a"), ("ph", "f"), ("v", "w"), ("y ", "i ")]:
        name = name.replace(src, dst)
    for w in [" the ", " shop ", " store "]:
        name = f" {name} ".replace(w, " ")
    return " ".join(name.split())


def _candidate_names(elem: dict) -> list[str]:
    tags = elem.get("tags", {})
    names = []
    for key in ["name", "name:en", "name:hi", "name:mr", "name:ta", "alt_name"]:
        v = tags.get(key)
        if v and v not in names:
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
    if not q:
        return 0.0
    best = 0.0
    for name in candidate_names:
        n = _normalise_name(name)
        s1 = fuzz.token_set_ratio(q, n) / 100.0
        # Avoid inflating tiny (<=4 char) candidate names against long multi-word queries
        if len(n) <= 4 and n not in q.split():
            s2 = fuzz.ratio(q, n) / 100.0
        else:
            s2 = fuzz.partial_ratio(q, n) / 100.0
        best = max(best, 0.55 * s1 + 0.45 * s2)
    return best


def _matches_category(tags: dict, category: Optional[str]) -> bool:
    if not category:
        return False
    for k, v in _CATEGORY_TAGS.get(category, []):
        if tags.get(k) == v:
            return True
    amenity = (tags.get("amenity", "") + " " + tags.get("shop", "")).lower()
    return category.lower() in amenity


def _road_ways(elements: list[dict]) -> list[dict]:
    return [
        e for e in elements
        if e.get("type") == "way"
        and e.get("tags", {}).get("highway") in _HIGHWAY_TYPES
        and e.get("geometry")
    ]


def _road_label(elem: dict, pos: tuple[float, float], road_ways: list[dict]) -> str:
    tags = elem.get("tags", {})
    if tags.get("addr:street"):
        return tags["addr:street"]
    _, road_name = nearest_road_from_ways(pos[0], pos[1], road_ways)
    if road_name:
        return road_name
    if tags.get("addr:suburb"):
        return tags["addr:suburb"]
    return f"{pos[0]:.4f}, {pos[1]:.4f}"


async def resolve_location(
    parsed: list[dict],
    gps: Optional[dict],
    lang: str,
    whisper: bool,
    area_hint: Optional[str],
    use_fixture: bool,
    trace: Optional[list[dict[str, Any]]] = None,
) -> dict:
    if trace is not None:
        trace.append({
            "step": "parsed_landmarks",
            "ms": 0.0,
            "detail": f"{len(parsed)} landmark(s)",
            "data": {
                "landmarks": [
                    {"text": lm.get("text"), "relation": lm.get("relation"), "category": lm.get("category")}
                    for lm in parsed
                ],
            },
        })
    if not parsed and not gps:
        if trace is not None:
            trace.append({"step": "final_pin", "ms": 0.0, "detail": "no GPS or landmark"})
        return _no_match_response(lang, reason="empty")

    lat = gps["lat"] if gps else None
    lng = gps["lng"] if gps else None
    acc = gps.get("acc", 50.0) if gps else 50.0
    # Scale search radius with reported GPS accuracy: max(1 km, 2 * acc), capped at 3 km
    radius = max(1000, min(3000, int(round(2 * acc)))) if acc else 1000
    prox_decay = max(350.0, float(acc) * 2.5) if acc else 350.0

    # Extract area_hint from parsed extras if not explicitly passed
    if not area_hint:
        for lm in parsed:
            ah = lm.get("extras", {}).get("area_hint")
            if ah:
                area_hint = str(ah)
                break

    # Without GPS, geocode area_hint through Nominatim
    if lat is None and area_hint:
        if use_fixture:
            # Deterministic fixture anchor for offline testing
            lat, lng = 19.0760, 72.8777
            acc = 500.0
        else:
            coords = await geocode_area(area_hint, trace=trace)
            if coords:
                lat, lng = coords
                acc = 500.0

    # Fetch candidates
    if lat is not None and lng is not None:
        if trace is not None:
            trace.append({
                "step": "query_plan",
                "ms": 0.0,
                "detail": "Current broad Overpass lookup",
                "data": {
                    "service": "overpass",
                    "radius_m": radius,
                    "filters": ['nwr["name"]', 'way["highway"]'],
                    "landmarks": [lm.get("text") for lm in parsed],
                },
            })
        elements, overpass_source = await fetch_candidates(lat, lng, radius, use_fixture, trace=trace)
    else:
        elements, overpass_source = [], "fixture" if use_fixture else "none"

    if trace is not None:
        trace.append({
            "step": "candidate_source",
            "ms": 0.0,
            "detail": f"{overpass_source}: {len(elements)} source element(s)",
            "data": {
                "source": overpass_source,
                "candidate_element_count": len(elements),
                "fixture_notice": overpass_source == "fixture" and not use_fixture,
                "demo_mode": bool(use_fixture),
            },
        })

    road_ways = _road_ways(elements)

    # Named candidates (exclude highways)
    named = [
        e for e in elements
        if e.get("tags", {}).get("name")
        and e.get("type") in ("node", "way", "relation")
        and "highway" not in e.get("tags", {})
    ]

    mem_aliases = []
    if lat is not None and lng is not None:
        mem_aliases = await get_aliases_near(lat, lng, radius)

    matched_landmarks = []
    for lm in parsed:
        query = lm["text"]
        category = lm.get("category")
        hints = lm.get("hints", {})
        is_colour_only = bool(
            hints.get("color")
            and category
            and query.strip().lower() in _GENERIC_CATEGORY_WORDS
        )

        scored = []

        if is_colour_only:
            # Colour-only descriptors (e.g. "neele mandir") match by category, never by name
            for elem in named:
                tags = elem.get("tags", {})
                if not _matches_category(tags, category):
                    continue
                pos = _candidate_lat_lng(elem)
                if pos is None:
                    continue
                dist = haversine(lat, lng, pos[0], pos[1]) if lat is not None else 0.0
                nearness = math.exp(-dist / 500.0) if lat is not None else 0.7
                scored.append({
                    "name": _candidate_names(elem)[0],
                    "lat": pos[0],
                    "lng": pos[1],
                    "score": round(0.75 * nearness + 0.25, 3),
                    "fuzzy": 0.75,
                    "score_components": {
                        "name_similarity": 0.75,
                        "category_match": True,
                        "proximity": round(nearness, 4),
                        "distance_m": round(dist, 1),
                    },
                    "source": "category_colour",
                    "elem": elem,
                })
        else:
            for elem in named:
                cnames = _candidate_names(elem)
                if not cnames:
                    continue
                pos = _candidate_lat_lng(elem)
                if pos is None:
                    continue

                fuzzy = _fuzzy_score(query, cnames)
                score = fuzzy
                category_match = _matches_category(elem.get("tags", {}), category)

                if category_match:
                    score = min(1.0, score + 0.15)

                if lat is not None and lng is not None:
                    dist = haversine(lat, lng, pos[0], pos[1])
                    if dist > radius:
                        continue
                    nearness = math.exp(-dist / prox_decay)
                    score = 0.70 * score + 0.30 * nearness
                else:
                    dist = 0.0

                # Require genuine text similarity (unless boosted strongly)
                if fuzzy >= 0.45:
                    scored.append({
                        "name": cnames[0],
                        "lat": pos[0],
                        "lng": pos[1],
                        "dist_m": dist,
                        "score": score,
                        "fuzzy": fuzzy,
                        "score_components": {
                            "name_similarity": round(fuzzy, 4),
                            "category_match": category_match,
                            "category_boost": 0.15 if category_match else 0.0,
                            "proximity": round(nearness, 4) if lat is not None else None,
                            "proximity_scale_m": round(prox_decay, 1) if lat is not None else None,
                            "distance_m": round(dist, 1),
                            "combined_score": round(score, 4),
                        },
                        "source": "osm",
                        "elem": elem,
                    })

        # Name-biased Photon fallback if nothing matched locally; widen 3 km -> 10 km if needed
        if not scored and not is_colour_only and not use_fixture:
            for step_r in dict.fromkeys([radius, 3000, 10000]):
                photon_elems = await search_photon(query, lat=lat, lng=lng, radius_m=step_r, limit=6, trace=trace)
                for elem in photon_elems:
                    cnames = _candidate_names(elem)
                    pos = _candidate_lat_lng(elem)
                    if not cnames or pos is None:
                        continue
                    fuzzy = _fuzzy_score(query, cnames)
                    if fuzzy < 0.45:
                        continue
                    dist = haversine(lat, lng, pos[0], pos[1]) if (lat is not None and lng is not None) else 0.0
                    nearness = math.exp(-dist / prox_decay) if (lat is not None and lng is not None) else 0.7
                    scored.append({
                        "name": cnames[0],
                        "lat": pos[0],
                        "lng": pos[1],
                        "dist_m": dist,
                        "score": 0.70 * fuzzy + 0.30 * nearness,
                        "fuzzy": fuzzy,
                        "score_components": {
                            "name_similarity": round(fuzzy, 4),
                            "category_match": _matches_category(elem.get("tags", {}), category),
                            "category_boost": 0.0,
                            "proximity": round(nearness, 4),
                            "proximity_scale_m": round(prox_decay, 1),
                            "distance_m": round(dist, 1),
                            "combined_score": round(0.70 * fuzzy + 0.30 * nearness, 4),
                        },
                        "source": "photon",
                        "elem": elem,
                    })
                if scored:
                    break

        # Add memory aliases
        for ma in mem_aliases:
            fuzzy = _fuzzy_score(query, [ma["alias_raw"]])
            if fuzzy >= 0.55:
                mscore = min(1.0, 0.5 * fuzzy + 0.5 * ma["score"])
                scored.append({
                    "name": ma["alias_raw"],
                    "lat": ma["lat"],
                    "lng": ma["lng"],
                    "score": mscore,
                    "fuzzy": fuzzy,
                    "score_components": {
                        "name_similarity": round(fuzzy, 4),
                        "category_match": None,
                        "category_boost": 0.0,
                        "proximity": None,
                        "combined_score": round(mscore, 4),
                    },
                    "source": "memory",
                    "elem": {"tags": {}},
                })

        # Prefer candidates within 500 m first when GPS is accurate; expand to 1 km (radius) if none match
        if lat is not None and (not acc or acc <= 100):
            within_500 = [x for x in scored if x.get("dist_m", 0.0) <= 500.0]
            if within_500:
                scored = within_500

        scored.sort(key=lambda x: (x["score"], -x.get("dist_m", 0.0)), reverse=True)
        top = scored[:5]

        if trace is not None:
            trace.append({
                "step": "candidate_ranking",
                "ms": 0.0,
                "detail": f"{len(scored)} candidate(s) scored for {query}",
                "data": {
                    "query": query,
                    "category": category,
                    "candidates": [
                        {
                            "name": c["name"],
                            "lat": c["lat"],
                            "lng": c["lng"],
                            "source": c["source"],
                            "score": round(c["score"], 4),
                            "score_components": c.get("score_components", {}),
                        }
                        for c in scored
                    ],
                },
            })

        # Check disambiguation: top 2 within 0.08 score and > 100 m apart
        if len(top) >= 2 and abs(top[0]["score"] - top[1]["score"]) < 0.08:
            dist_apart = haversine(top[0]["lat"], top[0]["lng"], top[1]["lat"], top[1]["lng"])
            if dist_apart > 100.0:
                if trace is not None:
                    trace.append({
                        "step": "chosen_candidate",
                        "ms": 0.0,
                        "detail": "asking customer to disambiguate",
                        "data": {"candidates": [top[0], top[1]], "distance_apart_m": round(dist_apart, 1)},
                    })
                return _disambiguation_response(lm, top[:2], road_ways, lang)

        best = top[0] if top else None
        if trace is not None:
            trace.append({
                "step": "chosen_candidate",
                "ms": 0.0,
                "detail": best["name"] if best else "none",
                "data": {
                    "landmark": query,
                    "chosen": {
                        "name": best["name"],
                        "lat": best["lat"],
                        "lng": best["lng"],
                        "score": round(best["score"], 4),
                        "score_components": best.get("score_components", {}),
                    } if best else None,
                },
            })
        matched_landmarks.append({
            "landmark": lm,
            "best": best,
            "top": top[:3],
            "considered": scored,
        })

    # Generate hypothesis lists per matched landmark (at most 3 landmarks → ≤ 8 combos)
    lm_hypos: list[list[dict]] = []
    for ml in matched_landmarks[:3]:
        best = ml["best"]
        lm = ml["landmark"]
        if best is None:
            continue
        blat, blng = best["lat"], best["lng"]
        road_pt, _ = nearest_road_from_ways(blat, blng, road_ways)
        hypos = constraint_hypotheses(blat, blng, road_pt, lm["relation"])
        for h in hypos:
            h["match_score"] = best["score"]
            h["landmark_name"] = best["name"]
        lm_hypos.append(hypos)

    if not lm_hypos and (lat is None or lng is None):
        return _no_match_response(lang, reason="no_match")

    # Solve best combination across hypotheses
    best_pin: Optional[tuple[float, float]] = None
    best_residual = float("inf")
    best_combo: tuple[dict, ...] = ()

    if lm_hypos:
        gps_weight = (1.0 / max(acc, 10.0) ** 2) if (lat is not None and lng is not None) else 0.0
        for combo in product(*lm_hypos):
            pts = [(h["lat"], h["lng"]) for h in combo]
            wts = [h["match_score"] / (h["sigma"] ** 2) for h in combo]
            if lat is not None and lng is not None and gps_weight > 0:
                pts_with_gps = pts + [(lat, lng)]
                wts_with_gps = wts + [gps_weight]
            else:
                pts_with_gps = pts
                wts_with_gps = wts

            candidate_pin = weighted_mean_point(pts_with_gps, wts_with_gps)
            res = compute_residual(candidate_pin, pts_with_gps, wts_with_gps)
            if res < best_residual:
                best_residual = res
                best_pin = candidate_pin
                best_combo = combo
    else:
        # No landmark matched, GPS exists
        best_pin = (lat, lng)
        best_residual = float(acc ** 2)

    pin_lat, pin_lng = best_pin  # type: ignore[misc]
    n_lm = len(lm_hypos)
    mean_match = (
        sum(ml["best"]["score"] for ml in matched_landmarks if ml["best"]) / n_lm
    ) if n_lm else 0.0
    gps_agreement = (
        1.0 - min(1.0, haversine(lat, lng, pin_lat, pin_lng) / 200.0)
        if (lat is not None and lng is not None)
        else 0.5
    )

    confidence = (
        0.5 * mean_match
        + 0.25 * (1.0 - min(1.0, math.sqrt(best_residual) / 100.0))
        + 0.15 * min(1.0, n_lm / 2.0)
        + 0.10 * gps_agreement
    ) if n_lm else 0.0
    confidence = round(min(1.0, max(0.0, confidence)), 3)

    radius_m = max(10, min(60, int(math.sqrt(best_residual)) if best_residual > 0 else 20))

    # DIGIPIN
    try:
        digipin_raw = encode_digipin(pin_lat, pin_lng)
        digipin = format_digipin(digipin_raw)
    except Exception as exc:
        logger.warning("DIGIPIN encode failed: %s", exc)
        digipin = "N/A"

    # Read-back
    readback_text = build_readback(matched_landmarks, lang)
    readback_roman = build_readback_roman(matched_landmarks, lang)

    candidates_out = []
    for ml in matched_landmarks:
        for c in ml.get("considered", ml["top"]):
            candidates_out.append({
                "name": c["name"],
                "lat": c["lat"],
                "lng": c["lng"],
                "score": round(c["score"], 3),
                "source": c["source"],
                "distance_m": round(c.get("dist_m", 0.0), 1),
                "score_components": c.get("score_components", {}),
                "chosen": c is ml.get("best"),
            })

    constraints_out = [
        {
            "lat": h["lat"],
            "lng": h["lng"],
            "kind": h["kind"],
            "landmark": h.get("landmark_name"),
        }
        for h in best_combo
    ]

    threshold = 0.4 if whisper else 0.5
    if n_lm == 0:
        if lat is not None and acc <= 30:
            status = "teach"
            pin_lat, pin_lng = lat, lng
            try:
                digipin = format_digipin(encode_digipin(pin_lat, pin_lng))
            except Exception:
                digipin = "N/A"
            radius_m = int(acc)
        else:
            return _no_match_response(lang, reason="no_match")
    else:
        status = "ok" if confidence >= threshold else "low_confidence"

    chosen_candidate = next(
        (ml["best"] for ml in matched_landmarks if ml.get("best")),
        None,
    )
    relation_phrase = ", ".join(
        f"{ml['landmark']['text']} {ml['landmark']['relation']}"
        for ml in matched_landmarks if ml.get("best")
    )
    if trace is not None:
        trace.append({
            "step": "final_pin",
            "ms": 0.0,
            "detail": f"{status}: {pin_lat:.6f}, {pin_lng:.6f}",
            "data": {
                "pin": {"lat": pin_lat, "lng": pin_lng, "radius_m": radius_m},
                "digipin": digipin,
                "confidence": confidence,
                "chosen_candidate": {
                    "name": chosen_candidate["name"],
                    "lat": chosen_candidate["lat"],
                    "lng": chosen_candidate["lng"],
                    "score": round(chosen_candidate["score"], 4),
                } if chosen_candidate else None,
                "relation_phrase": relation_phrase,
            },
        })

    return {
        "status": status,
        "pin": {"lat": pin_lat, "lng": pin_lng, "radius_m": radius_m},
        "digipin": digipin,
        "confidence": confidence,
        "parsed": parsed,
        "candidates": candidates_out,
        "constraints": constraints_out,
        "chosen_candidate": ({
            "name": chosen_candidate["name"],
            "lat": chosen_candidate["lat"],
            "lng": chosen_candidate["lng"],
            "score": round(chosen_candidate["score"], 4),
            "source": chosen_candidate["source"],
        } if chosen_candidate else None),
        "relation_phrase": relation_phrase,
        "readback": {"text": readback_text, "lang": lang, "roman": readback_roman},
        "overpass_source": overpass_source,
    }


def _no_match_response(lang: str, reason: str = "no_match") -> dict:
    msg = {
        "hi": "कोई जगह नहीं मिली। एक और लैंडमार्क बताएं।",
        "en": "No matching landmark found. Try another landmark or tap the map.",
        "mr": "जागा सापडली नाही. दुसरी खूण सांगा.",
        "ta": "இடம் கிடைக்கவில்லை. வேறொரு அடையாளம் சொல்லுங்கள்.",
    }.get(lang, "No matching landmark found.")
    return {
        "status": "no_match",
        "pin": None,
        "digipin": None,
        "confidence": 0.0,
        "parsed": [],
        "candidates": [],
        "constraints": [],
        "readback": {"text": msg, "lang": lang, "roman": "Koi jagah nahi mili. Ek aur landmark batayein." if lang == "hi" else None},
        "overpass_source": "none",
    }


def _disambiguation_response(
    lm: dict,
    top2: list[dict],
    road_ways: list[dict],
    lang: str,
) -> dict:
    lbl1 = _road_label(top2[0].get("elem", {}), (top2[0]["lat"], top2[0]["lng"]), road_ways)
    lbl2 = _road_label(top2[1].get("elem", {}), (top2[1]["lat"], top2[1]["lng"]), road_ways)
    name = lm["text"]

    q_text = {
        "hi": f"दो {name} मिले। {lbl1} वाले या {lbl2} वाले?",
        "en": f"Found two {name}. Near {lbl1} or {lbl2}?",
        "mr": f"दोन {name} सापडले. {lbl1} की {lbl2}?",
        "ta": f"இரண்டு {name} கிடைத்தன. {lbl1} அல்லது {lbl2}?",
    }.get(lang, f"Found two {name}. {lbl1} or {lbl2}?")

    return {
        "status": "ambiguous",
        "pin": None,
        "digipin": None,
        "confidence": 0.0,
        "parsed": [lm],
        "candidates": [
            {
                "name": c["name"],
                "lat": c["lat"],
                "lng": c["lng"],
                "score": round(c["score"], 3),
                "source": c["source"],
            }
            for c in top2
        ],
        "constraints": [],
        "readback": {"text": q_text, "lang": lang, "roman": None},
        "question": {
            "text": q_text,
            "options": [
                {"label": f"1. {top2[0]['name']} ({lbl1})", "lat": top2[0]["lat"], "lng": top2[0]["lng"]},
                {"label": f"2. {top2[1]['name']} ({lbl2})", "lat": top2[1]["lat"], "lng": top2[1]["lng"]},
            ],
        },
        "overpass_source": top2[0].get("source", "live"),
    }
