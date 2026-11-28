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

import asyncio
import logging
import math
import re
import time
import unicodedata
from itertools import product
from typing import Any, Optional

from indic_transliteration.sanscript import (
    BENGALI, DEVANAGARI, GUJARATI, GURMUKHI, IAST, KANNADA,
    MALAYALAM, ORIYA, TAMIL, TELUGU, transliterate,
)
from rapidfuzz import fuzz

from backend.app.digipin_util import encode_digipin, format_digipin
from backend.app.deadline import Deadline
from backend.app.geo import (
    compute_residual,
    constraint_hypotheses,
    haversine,
    nearest_road_from_ways,
    weighted_mean_point,
)
from backend.app.memory import get_aliases_near
from backend.app.neighborhood import get_local_index
from backend.app.overpass import (
    fetch_landmark_candidates,
    geocode_area,
    load_fixture_candidates,
    search_nominatim,
    search_photon,
)
from backend.app.parser import CATEGORY_LEXICON
from backend.app.readback import build_readback, build_readback_roman

logger = logging.getLogger(__name__)

_HIGHWAY_TYPES = {
    "motorway", "trunk", "primary", "secondary", "tertiary",
    "residential", "service", "unclassified",
}

_INDIC_SCHEMES = [
    (0x0900, 0x097F, DEVANAGARI),
    (0x0980, 0x09FF, BENGALI),
    (0x0A00, 0x0A7F, GURMUKHI),
    (0x0A80, 0x0AFF, GUJARATI),
    (0x0B00, 0x0B7F, ORIYA),
    (0x0B80, 0x0BFF, TAMIL),
    (0x0C00, 0x0C7F, TELUGU),
    (0x0C80, 0x0CFF, KANNADA),
    (0x0D00, 0x0D7F, MALAYALAM),
]

_NAME_FIELDS = ("name", "brand", "operator", "alt_name", "short_name", "name:en", "name:hi", "name:mr", "name:ta")
_NAME_VARIANTS = (("ksh", "x"), ("ks", "x"), ("ee", "i"), ("oo", "u"), ("aa", "a"), ("ph", "f"), ("v", "w"))


def _strip_diacritics(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _fold_name_spelling(text: str) -> str:
    text = _strip_diacritics(unicodedata.normalize("NFKC", text)).lower()
    for src, dst in _NAME_VARIANTS:
        text = text.replace(src, dst)
    return text


def _category_name_stopwords() -> set[str]:
    words = {"the", "of"}
    for config in CATEGORY_LEXICON.values():
        for keyword in config.get("keywords", []):
            candidate = unicodedata.normalize("NFKC", str(keyword)).lower()
            for low, high, scheme in _INDIC_SCHEMES:
                if any(low <= ord(char) <= high for char in candidate):
                    try:
                        candidate = transliterate(candidate, scheme, IAST)
                    except Exception:
                        pass
                    break
            candidate = _fold_name_spelling(candidate)
            words.update(re.findall(r"[\w]+", candidate, flags=re.UNICODE))
    return words


_CATEGORY_NAME_STOPWORDS = _category_name_stopwords()


def _prepare_name(name: str) -> str:
    """Normalize spelling, punctuation, and supported Indic scripts for matching."""
    name = unicodedata.normalize("NFKC", name).lower().strip()
    for low, high, scheme in _INDIC_SCHEMES:
        if any(low <= ord(char) <= high for char in name):
            try:
                name = transliterate(name, scheme, IAST)
            except Exception:
                pass
            if scheme in (DEVANAGARI, GURMUKHI):
                # Match colloquial spellings while keeping IAST-style forms
                # usable through the same fuzzy path.
                name = re.sub(
                    r"([āīū])([bcdfghjklmnpqrstvwxyz])a(?=[bcdfghjklmnpqrstvwxyz])",
                    r"\1\2",
                    name,
                )
            break
    name = _fold_name_spelling(name)
    return re.sub(r"[^\w]+", " ", name, flags=re.UNICODE).strip()


def _normalise_name(name: str) -> str:
    name = _prepare_name(name)
    return " ".join(word for word in name.split() if word not in _CATEGORY_NAME_STOPWORDS)


def _candidate_names(elem: dict) -> list[str]:
    tags = elem.get("tags", {})
    names = []
    for key in _NAME_FIELDS:
        v = tags.get(key)
        if v and v not in names:
            names.append(v)
    return names


def _candidate_lat_lng(elem: dict) -> Optional[tuple[float, float]]:
    if "center" in elem:
        return elem["center"]["lat"], elem["center"]["lon"]
    if "lat" in elem and "lon" in elem:
        return elem["lat"], elem["lon"]
    geometry = elem.get("geometry") or []
    if geometry:
        points = [(float(point["lat"]), float(point["lon"])) for point in geometry if "lat" in point and "lon" in point]
        if points:
            return (
                sum(point[0] for point in points) / len(points),
                sum(point[1] for point in points) / len(points),
            )
    return None


def _fuzzy_score(query: str, candidate_names: list[str]) -> float:
    q = _normalise_name(query)
    if not q:
        return 0.0
    q_specific = _prepare_name(query)
    best = 0.0
    for name in candidate_names:
        n = _normalise_name(name)
        if not n:
            continue
        s1 = fuzz.token_set_ratio(q, n) / 100.0
        s2 = fuzz.WRatio(q, n) / 100.0
        s3 = fuzz.partial_ratio(q, n) / 100.0
        normalized_score = 0.40 * s1 + 0.40 * s2 + 0.20 * s3

        # Preserve category-like details in a spoken proper name as a light
        # signal while keeping generic category words from dominating matching.
        n_specific = _prepare_name(name)
        raw1 = fuzz.token_set_ratio(q_specific, n_specific) / 100.0
        raw2 = fuzz.WRatio(q_specific, n_specific) / 100.0
        raw3 = fuzz.partial_ratio(q_specific, n_specific) / 100.0
        raw_score = 0.40 * raw1 + 0.40 * raw2 + 0.20 * raw3
        query_tokens = set(q_specific.split())
        candidate_tokens = set(n_specific.split())
        token_coverage = len(query_tokens & candidate_tokens) / len(query_tokens) if query_tokens else 0.0
        specific_score = 0.50 * raw_score + 0.50 * token_coverage
        best = max(best, 0.85 * normalized_score + 0.15 * specific_score)
    return best


def _matches_category(tags: dict, category: Optional[str]) -> bool:
    if not category:
        return False
    for tag in CATEGORY_LEXICON.get(category, {}).get("osm_tags", []):
        if any(str(tags.get(k, "")).lower() == str(v).lower() for k, v in tag.items()):
            return True
    return False


def _category_tags(category: Optional[str]) -> list[dict[str, str]]:
    return [
        {str(key): str(value)}
        for item in CATEGORY_LEXICON.get(category or "", {}).get("osm_tags", [])
        for key, value in item.items()
    ]


def _category_factor(tags: dict, category: Optional[str]) -> float:
    if not category:
        return 1.0
    if _matches_category(tags, category):
        return 1.0
    # External geocoders often omit the OSM feature tags but still return an exact name.
    if not any(key in tags for config in CATEGORY_LEXICON.values() for tag in config.get("osm_tags", []) for key in tag):
        return 0.8
    return 0.45


def _brand_factor(query: Optional[str], tags: dict) -> tuple[float, bool]:
    if not query:
        return 1.0, False
    brands = [str(tags[key]) for key in ("brand", "operator") if tags.get(key)]
    if not brands:
        return 1.0, False
    score = _fuzzy_score(query, brands)
    return (1.0 if score >= 0.65 else 0.55), score >= 0.65


def _candidate_anchor(
    elem: dict,
    road_ways: list[dict],
    entrances: list[dict],
    gps: Optional[tuple[float, float]],
) -> tuple[Optional[tuple[float, float]], Optional[tuple[float, float]]]:
    """Prefer a nearby named entrance or building edge over a way's center point."""
    center = _candidate_lat_lng(elem)
    if center is None:
        return None, None
    road_point, _ = nearest_road_from_ways(center[0], center[1], road_ways)
    geometry = elem.get("geometry") or []
    polygon = len(geometry) >= 4 and (
        geometry[0].get("lat") == geometry[-1].get("lat")
        and geometry[0].get("lon") == geometry[-1].get("lon")
    )

    if polygon:
        reference = road_point or gps or center
        boundary, _ = nearest_road_from_ways(
            reference[0], reference[1], [{"geometry": geometry}],
        )
        anchor = boundary or center
    else:
        anchor = center

    nearby_entrances = []
    for entrance in entrances:
        entrance_pos = _candidate_lat_lng(entrance)
        if entrance_pos and haversine(center[0], center[1], entrance_pos[0], entrance_pos[1]) <= 60:
            nearby_entrances.append(entrance_pos)
    if nearby_entrances:
        target = road_point or gps or anchor
        anchor = min(nearby_entrances, key=lambda point: haversine(target[0], target[1], point[0], point[1]))
    return anchor, road_point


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
    return "nearby street"


async def resolve_location(
    parsed: list[dict],
    gps: Optional[dict],
    lang: str,
    whisper: bool,
    area_hint: Optional[str],
    use_fixture: bool,
    trace: Optional[list[dict[str, Any]]] = None,
    deadline: Optional[Deadline] = None,
) -> dict:
    """Resolve each spoken landmark against nearby, category-filtered live OSM data."""
    if trace is not None:
        trace.append({
            "step": "parsed_landmarks",
            "ms": 0.0,
            "detail": f"{len(parsed)} landmark(s)",
            "data": {
                "landmarks": [
                    {
                        "text": lm.get("text"),
                        "name_query": lm.get("name_query"),
                        "relation": lm.get("relation"),
                        "category": lm.get("category"),
                    }
                    for lm in parsed
                ],
            },
        })
    if not parsed and not gps:
        if trace is not None:
            trace.append({"step": "final_pin", "ms": 0.0, "detail": "no GPS or landmark"})
        return _no_match_response(lang, reason="empty")

    lat = gps.get("lat") if gps else None
    lng = gps.get("lng") if gps else None
    acc = float(gps.get("acc", 50.0)) if gps else 500.0
    has_gps = gps is not None

    if not area_hint:
        for lm in parsed:
            hint = lm.get("extras", {}).get("area_hint")
            if hint:
                area_hint = str(hint)
                break

    if lat is None and use_fixture:
        fixture_elements = load_fixture_candidates()
        fixture_points = [
            _candidate_lat_lng(elem)
            for elem in fixture_elements
            if elem.get("type") in ("node", "way", "relation")
            and "highway" not in elem.get("tags", {})
            and _candidate_lat_lng(elem) is not None
        ]
        if fixture_points:
            lat = sum(point[0] for point in fixture_points) / len(fixture_points)
            lng = sum(point[1] for point in fixture_points) / len(fixture_points)
            acc = 500.0
            if trace is not None:
                trace.append({
                    "step": "fixture_anchor",
                    "ms": 0.0,
                    "detail": "derived from explicit demo fixture",
                    "data": {"source": "fixture", "element_count": len(fixture_points)},
                })
    elif lat is None and area_hint:
        coords = await geocode_area(area_hint, trace=trace, deadline=deadline)
        if coords:
            lat, lng = coords
            acc = 500.0

    if lat is None or lng is None:
        result = _no_match_response(lang, reason="no_location")
        result["overpass_source"] = "none"
        if trace is not None:
            trace.append({"step": "final_pin", "ms": 0.0, "detail": "no user fix or geocoded area"})
        return result

    scaled_radius = max(1000, min(3000, int(round(2 * acc)))) if acc else 1000
    proximity_scale = max(350.0, acc * 2.0)
    location = (float(lat), float(lng))
    sources_seen: list[str] = []
    matched_landmarks: list[dict[str, Any]] = []
    memory_aliases = await get_aliases_near(lat, lng, scaled_radius)
    index_started = time.perf_counter()
    local_index = None if use_fixture else await get_local_index(lat, lng)
    if trace is not None:
        trace.append({
            "step": "local_index",
            "ms": round((time.perf_counter() - index_started) * 1000, 1),
            "detail": (
                f"{len(local_index.get('elements', []))} feature(s) from {local_index.get('source')}"
                if local_index else "no warm neighborhood tile"
            ),
            "data": {
                "source": local_index.get("source") if local_index else "none",
                "age_s": round(local_index.get("age_s", 0.0), 1) if local_index else None,
                "feature_count": len(local_index.get("elements", [])) if local_index else 0,
                "radius_m": 1500,
            },
        })

    def score_elements(
        elements: list[dict],
        source: str,
        radius_m: int,
        name_query: Optional[str],
        category: Optional[str],
        hints: dict,
        road_ways: list[dict],
        entrances: list[dict],
    ) -> list[dict[str, Any]]:
        scored: list[dict[str, Any]] = []
        colour_only = bool(hints.get("color") and not name_query)
        for elem in elements:
            tags = elem.get("tags", {})
            if elem.get("type") == "way" and tags.get("highway"):
                continue
            names = _candidate_names(elem)
            category_match = _matches_category(tags, category)
            if not names and not category_match:
                continue
            if name_query:
                if not names:
                    continue
                similarity = _fuzzy_score(name_query, names)
                if similarity < 0.70:
                    continue
            else:
                similarity = 0.85 if colour_only else (1.0 if category_match else 0.0)
                if similarity <= 0:
                    continue

            center = _candidate_lat_lng(elem)
            anchor, road_point = _candidate_anchor(elem, road_ways, entrances, location)
            if center is None or anchor is None:
                continue
            distance_m = haversine(location[0], location[1], anchor[0], anchor[1])
            if distance_m > radius_m + max(60.0, acc):
                continue

            proximity = math.exp(-distance_m / proximity_scale)
            category_factor = _category_factor(tags, category)
            brand_factor, brand_match = _brand_factor(name_query, tags)
            score = similarity * category_factor * brand_factor * proximity
            display_name = names[0] if names else (category or "nearby place")
            scored.append({
                "name": display_name,
                "lat": anchor[0],
                "lng": anchor[1],
                "center_lat": center[0],
                "center_lng": center[1],
                "dist_m": distance_m,
                "score": score,
                "fuzzy": similarity,
                "score_components": {
                    "name_similarity": round(similarity, 4),
                    "category_match": category_match,
                    "category_factor": round(category_factor, 4),
                    "brand_match": brand_match,
                    "brand_factor": round(brand_factor, 4),
                    "proximity": round(proximity, 4),
                    "proximity_scale_m": round(proximity_scale, 1),
                    "distance_m": round(distance_m, 1),
                    "combined_score": round(score, 4),
                },
                "source": source,
                "elem": elem,
                "road_point": road_point,
                "road_ways": road_ways,
            })
        return scored

    for landmark_index, lm in enumerate(parsed):
        spoken_text = str(lm.get("text", "")).strip()
        name_query = str(lm.get("name_query") or "").strip() or None
        latin_name_query = str(lm.get("name_query_latin") or "").strip() or None
        category = lm.get("category")
        hints = lm.get("hints") or {}
        scored: list[dict[str, Any]] = []
        selected_road_ways: list[dict] = []
        used_radius = 0
        query_text = name_query or None
        category_tags = _category_tags(category)

        used_radius = scaled_radius
        local_scored: list[dict[str, Any]] = []
        local_source = local_index.get("source") if local_index else None
        if local_index:
            local_elements = local_index.get("elements", [])
            local_roads = _road_ways(local_elements)
            local_entrances = [
                elem for elem in local_elements
                if elem.get("tags", {}).get("entrance")
            ]
            local_scored = score_elements(
                local_elements,
                local_source or "index",
                1500,
                query_text,
                category,
                hints,
                local_roads,
                local_entrances,
            )
            scored.extend(local_scored)
            if local_scored:
                sources_seen.append(local_source or "index")
                selected_road_ways = local_roads
        local_best = max(local_scored, key=lambda item: item["score"], default=None)
        local_confident = bool(
            local_best
            and local_best.get("fuzzy", 0.0) >= 0.88
            and local_best.get("score_components", {}).get("category_factor", 1.0) >= 0.8
            and local_best.get("dist_m", float("inf")) <= 1500
        )
        if trace is not None:
            trace.append({
                "step": "query_plan",
                "ms": 0.0,
                "detail": f"Parallel landmark lookup {landmark_index + 1}",
                "data": {
                    "service": "overpass",
                    "radius_m": used_radius,
                    "name_query": name_query,
                    "category": category,
                    "category_tags": category_tags,
                    "parallel_sources": (
                        ["index"] if local_confident
                        else ["overpass", "photon", "nominatim"] if not use_fixture
                        else ["fixture"]
                    ),
                },
            })
        overpass_args = {
            "use_fixture": use_fixture,
            "trace": trace,
        }
        if deadline is not None:
            overpass_args["deadline"] = deadline
        lookup_tasks = [] if local_confident else [
            ("overpass", fetch_landmark_candidates(
                lat, lng, used_radius, name_query, category_tags, **overpass_args,
            )),
        ]
        fallback_queries: list[str] = []
        for query in (name_query or spoken_text, latin_name_query):
            if query and all(query.casefold() != existing.casefold() for existing in fallback_queries):
                fallback_queries.append(query)
        if fallback_queries and not use_fixture and not local_confident:
            search_args = {"lat": lat, "lng": lng, "radius_m": 3000, "trace": trace}
            if deadline is not None:
                search_args["deadline"] = deadline
            for fallback_query in fallback_queries:
                lookup_tasks.extend([
                    ("photon", search_photon(fallback_query, limit=50, **search_args)),
                    ("nominatim", search_nominatim(fallback_query, **search_args)),
                ])

        lookup_results = await asyncio.gather(
            *(task for _, task in lookup_tasks),
            return_exceptions=True,
        )
        for (service, _), result in zip(lookup_tasks, lookup_results):
            if service == "overpass" and not isinstance(result, BaseException):
                elements, source = result
            elif service == "overpass":
                elements, source = [], "unavailable"
            else:
                elements = result if isinstance(result, list) else []
                source = service
            sources_seen.append(source)
            roads = _road_ways(elements) if service == "overpass" else []
            entrances = [elem for elem in elements if elem.get("tags", {}).get("entrance")] if service == "overpass" else []
            source_scored = score_elements(
                elements, source, used_radius, query_text, category, hints, roads, entrances,
            )
            scored.extend(source_scored)
            if source_scored and not selected_road_ways:
                selected_road_ways = roads

        # Confirmed user memory can contribute a nearby place alias.
        ranking_started = time.perf_counter()
        alias_query = name_query or spoken_text
        for alias in memory_aliases:
            similarity = _fuzzy_score(alias_query, [alias["alias_raw"]]) if alias_query else 0.0
            if similarity < 0.55:
                continue
            distance_m = haversine(lat, lng, alias["lat"], alias["lng"])
            if distance_m > scaled_radius:
                continue
            proximity = math.exp(-distance_m / proximity_scale)
            score = similarity * proximity
            scored.append({
                "name": alias["alias_raw"],
                "lat": alias["lat"],
                "lng": alias["lng"],
                "center_lat": alias["lat"],
                "center_lng": alias["lng"],
                "dist_m": distance_m,
                "score": score,
                "fuzzy": similarity,
                "score_components": {
                    "name_similarity": round(similarity, 4),
                    "category_match": None,
                    "brand_match": None,
                    "proximity": round(proximity, 4),
                    "proximity_scale_m": round(proximity_scale, 1),
                    "distance_m": round(distance_m, 1),
                    "combined_score": round(score, 4),
                },
                "source": "memory",
                "elem": {"tags": {"name": alias["alias_raw"]}},
                "road_point": None,
                "road_ways": [],
            })

        # Keep one representative of the same OSM object even when overlapping map queries return it twice.
        deduped: dict[tuple[str, float, float], dict[str, Any]] = {}
        for candidate in scored:
            key = (
                _normalise_name(candidate["name"]),
                round(candidate["lat"], 6),
                round(candidate["lng"], 6),
            )
            current = deduped.get(key)
            if current is None or candidate["score"] > current["score"]:
                deduped[key] = candidate
        scored = sorted(
            deduped.values(),
            key=lambda candidate: (candidate["score"], -candidate.get("dist_m", 0.0)),
            reverse=True,
        )
        ranking_ms = round((time.perf_counter() - ranking_started) * 1000, 1)

        if trace is not None:
            source_names = sorted({candidate["source"] for candidate in scored})
            trace.append({
                "step": "candidate_source",
                "ms": ranking_ms,
                "detail": f"{', '.join(source_names) if source_names else 'none'} served {len(scored)} candidate(s)",
                "data": {
                    "landmark": spoken_text,
                    "sources": source_names,
                    "candidate_count": len(scored),
                    "fixture_notice": bool(use_fixture),
                    "demo_mode": bool(use_fixture),
                },
            })
            trace.append({
                "step": "candidate_ranking",
                "ms": ranking_ms,
                "detail": f"{len(scored)} candidate(s) scored for {spoken_text}",
                "data": {
                    "query": name_query,
                    "category": category,
                    "radius_m": used_radius,
                    "candidates": [
                        {
                            "name": candidate["name"],
                            "lat": candidate["lat"],
                            "lng": candidate["lng"],
                            "source": candidate["source"],
                            "score": round(candidate["score"], 4),
                            "score_components": candidate["score_components"],
                        }
                        for candidate in scored
                    ],
                },
            })

        if len(scored) >= 2 and abs(scored[0]["score"] - scored[1]["score"]) < 0.08:
            apart_m = haversine(scored[0]["lat"], scored[0]["lng"], scored[1]["lat"], scored[1]["lng"])
            if apart_m > 100.0:
                if trace is not None:
                    trace.append({
                        "step": "chosen_candidate",
                        "ms": 0.0,
                        "detail": "customer disambiguation required",
                        "data": {
                            "options": [
                                {key: value for key, value in candidate.items() if key not in ("elem", "road_ways", "road_point")}
                                for candidate in scored[:2]
                            ],
                            "distance_apart_m": round(apart_m, 1),
                        },
                    })
                source_summary = _source_summary(sources_seen, scored)
                response = _disambiguation_response(
                    lm, scored[:2], scored[0].get("road_ways", selected_road_ways), lang, location,
                )
                response["overpass_source"] = source_summary
                response["candidate_sources"] = sorted({c["source"] for c in scored})
                response["using_demo_data"] = bool(use_fixture)
                return response

        best = scored[0] if scored else None
        if trace is not None:
            trace.append({
                "step": "chosen_candidate",
                "ms": 0.0,
                "detail": best["name"] if best else "none",
                "data": {
                    "landmark": spoken_text,
                    "chosen": {
                        "name": best["name"],
                        "lat": best["lat"],
                        "lng": best["lng"],
                        "score": round(best["score"], 4),
                        "source": best["source"],
                        "score_components": best["score_components"],
                    } if best else None,
                },
            })
        matched_landmarks.append({
            "landmark": lm,
            "best": best,
            "top": scored[:3],
            "considered": scored,
            "road_ways": selected_road_ways,
        })

    matched = [item for item in matched_landmarks if item.get("best")]
    candidate_sources = sorted({
        candidate["source"]
        for item in matched_landmarks
        for candidate in item.get("considered", [])
    })
    source_summary = _source_summary(sources_seen, [
        candidate
        for item in matched_landmarks
        for candidate in item.get("considered", [])
    ])

    if not matched:
        if lat is not None and acc <= 30:
            pin_lat, pin_lng = location
            try:
                digipin = format_digipin(encode_digipin(pin_lat, pin_lng))
            except Exception:
                digipin = "N/A"
            if trace is not None:
                trace.append({
                    "step": "final_pin",
                    "ms": 0.0,
                    "detail": f"teach: {pin_lat:.6f}, {pin_lng:.6f}",
                    "data": {"pin": {"lat": pin_lat, "lng": pin_lng, "radius_m": int(acc)}, "digipin": digipin},
                })
            return {
                "status": "teach",
                "pin": {"lat": pin_lat, "lng": pin_lng, "radius_m": int(acc)},
                "digipin": digipin,
                "confidence": 0.0,
                "parsed": parsed,
                "candidates": [],
                "constraints": [],
                "chosen_candidate": None,
                "relation_phrase": "",
                "readback": {"text": build_readback([], lang), "lang": lang, "roman": build_readback_roman([], lang)},
                "overpass_source": source_summary,
                "candidate_sources": candidate_sources,
                "using_demo_data": bool(use_fixture),
            }
        result = _no_match_response(lang, reason="no_match")
        result["overpass_source"] = source_summary
        result["candidate_sources"] = candidate_sources
        result["using_demo_data"] = bool(use_fixture)
        if trace is not None:
            trace.append({"step": "final_pin", "ms": 0.0, "detail": "no matching place"})
        return result

    geometry_started = time.perf_counter()
    # Generate road-relative hypotheses from the selected building edge or entrance.
    lm_hypos: list[list[dict]] = []
    for item in matched[:3]:
        best = item["best"]
        landmark = item["landmark"]
        road_point = best.get("road_point")
        hypos = constraint_hypotheses(best["lat"], best["lng"], road_point, landmark["relation"])
        for hypothesis in hypos:
            hypothesis["match_score"] = best["score"]
            hypothesis["landmark_name"] = best["name"]
        lm_hypos.append(hypos)

    best_pin: Optional[tuple[float, float]] = None
    best_residual = float("inf")
    best_combo: tuple[dict, ...] = ()
    gps_weight = 1.0 / max(acc, 10.0) ** 2 if location else 0.0
    for combo in product(*lm_hypos):
        constraint_points = [(h["lat"], h["lng"]) for h in combo]
        weights = [h["match_score"] / (h["sigma"] ** 2) for h in combo]
        points = constraint_points + [location]
        all_weights = weights + [gps_weight]
        candidate_pin = weighted_mean_point(points, all_weights)
        residual = compute_residual(candidate_pin, points, all_weights)
        if residual < best_residual:
            best_residual = residual
            best_pin = candidate_pin
            best_combo = combo

    if best_pin is None:
        result = _no_match_response(lang, reason="no_match")
        result["overpass_source"] = source_summary
        return result

    if trace is not None:
        trace.append({
            "step": "geometry",
            "ms": round((time.perf_counter() - geometry_started) * 1000, 1),
            "detail": "road-relative hypotheses and GPS prior",
            "data": {"matched_landmarks": len(matched), "combinations_checked": 2 ** len(lm_hypos)},
        })

    pin_lat, pin_lng = best_pin
    mean_match = sum(item["best"]["score"] for item in matched) / len(matched)
    gps_agreement = 1.0 - min(1.0, haversine(lat, lng, pin_lat, pin_lng) / 200.0)
    confidence = (
        0.5 * mean_match
        + 0.25 * (1.0 - min(1.0, math.sqrt(best_residual) / 100.0))
        + 0.15 * min(1.0, len(matched) / 2.0)
        + 0.10 * gps_agreement
    )
    confidence = round(min(1.0, max(0.0, confidence)), 3)
    radius_m = max(10, min(60, int(math.sqrt(best_residual)) if best_residual > 0 else 20))

    try:
        digipin = format_digipin(encode_digipin(pin_lat, pin_lng))
    except Exception as exc:
        logger.warning("DIGIPIN encode failed: %s", exc)
        digipin = "N/A"

    readback_text = build_readback(matched, lang)
    readback_roman = build_readback_roman(matched, lang)
    chosen_ids = {id(item["best"]) for item in matched}
    candidates_out = []
    for item in matched_landmarks:
        for candidate in item.get("considered", []):
            candidates_out.append({
                "name": candidate["name"],
                "lat": candidate["lat"],
                "lng": candidate["lng"],
                "score": round(candidate["score"], 4),
                "source": candidate["source"],
                "distance_m": round(candidate.get("dist_m", 0.0), 1),
                "score_components": candidate["score_components"],
                "chosen": id(candidate) in chosen_ids,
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
    relation_phrase = ", ".join(
        f"{item['best']['name']} {item['landmark']['relation']}"
        for item in matched
    )
    chosen_candidate = matched[0]["best"]
    status = "ok" if confidence >= 0.8 else "low_confidence"
    fixture_notice = bool(use_fixture)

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
                    "source": chosen_candidate["source"],
                },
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
        "chosen_candidate": {
            "name": chosen_candidate["name"],
            "lat": chosen_candidate["lat"],
            "lng": chosen_candidate["lng"],
            "score": round(chosen_candidate["score"], 4),
            "source": chosen_candidate["source"],
        },
        "relation_phrase": relation_phrase,
        "readback": {"text": readback_text, "lang": lang, "roman": readback_roman},
        "overpass_source": source_summary,
        "candidate_sources": candidate_sources,
        "using_demo_data": fixture_notice,
    }


def _source_summary(sources_seen: list[str], candidates: list[dict[str, Any]]) -> str:
    """Report the source that actually served matching candidates."""
    candidate_sources = {str(candidate.get("source")) for candidate in candidates}
    for source in ("index", "cache", "live", "cached", "photon", "nominatim", "fixture", "memory"):
        if source in candidate_sources:
            return source
    for source in ("index", "cache", "live", "cached", "fixture", "photon", "nominatim", "unavailable"):
        if source in sources_seen:
            return source
    return "none"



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
    gps: tuple[float, float],
) -> dict:
    lbl1 = _road_label(top2[0].get("elem", {}), (top2[0]["lat"], top2[0]["lng"]), road_ways)
    lbl2 = _road_label(top2[1].get("elem", {}), (top2[1]["lat"], top2[1]["lng"]), road_ways)
    name = top2[0]["name"]
    d1 = int(round(top2[0].get("dist_m", haversine(gps[0], gps[1], top2[0]["lat"], top2[0]["lng"]))))
    d2 = int(round(top2[1].get("dist_m", haversine(gps[0], gps[1], top2[1]["lat"], top2[1]["lng"]))))

    q_text = {
        "hi": f"दो नज़दीकी जगहें मिलीं: {lbl1} पर {name}, {d1} मीटर; या {lbl2} पर, {d2} मीटर?",
        "en": f"Two nearby matches: {name} on {lbl1}, {d1} metres away, or on {lbl2}, {d2} metres away?",
        "mr": f"दोन जवळची ठिकाणे: {lbl1} वरील {name}, {d1} मीटर; की {lbl2} वरील, {d2} मीटर?",
        "ta": f"அருகில் இரண்டு இடங்கள்: {lbl1} சாலையில் {name}, {d1} மீட்டர்; அல்லது {lbl2} சாலையில், {d2} மீட்டர்?",
    }.get(lang, f"Two nearby matches: {name} on {lbl1}, {d1} metres away, or on {lbl2}, {d2} metres away?")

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
                "distance_m": round(c.get("dist_m", 0.0), 1),
                "score_components": c.get("score_components", {}),
            }
            for c in top2
        ],
        "constraints": [],
        "readback": {"text": q_text, "lang": lang, "roman": None},
        "question": {
            "text": q_text,
            "options": [
                {"label": f"1. {top2[0]['name']} — {lbl1} · {d1} m", "lat": top2[0]["lat"], "lng": top2[0]["lng"]},
                {"label": f"2. {top2[1]['name']} — {lbl2} · {d2} m", "lat": top2[1]["lat"], "lng": top2[1]["lng"]},
            ],
        },
        "overpass_source": top2[0].get("source", "live"),
    }
