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

from backend.app import community
from backend.app.digipin_util import encode_digipin, format_digipin
from backend.app.deadline import Deadline
from backend.app.geo import (
    compute_residual,
    constraint_hypotheses,
    haversine,
    nearest_road_from_ways,
    weighted_mean_point,
)
from backend.app.gazetteer import Gazetteer, element_names, gazetteer_for, name_quality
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
    local_wait_s: float = 0.0,
    caller: Optional[str] = None,
) -> dict:
    """Resolve spoken landmarks to one pin: warm local gazetteer first, staged network fallback, joint solve."""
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
            # A locality centroid only says "somewhere in this neighbourhood".
            acc = 800.0

    if lat is None or lng is None:
        result = _no_match_response(lang, reason="no_location")
        result["overpass_source"] = "none"
        if trace is not None:
            trace.append({"step": "final_pin", "ms": 0.0, "detail": "no user fix or geocoded area"})
        return result

    # ---- Search area and priors -------------------------------------------------
    # The distance prior ranks same-name places (nearest branch wins) but never
    # counts as doubt about identity, and never moves the pin.
    acc = max(5.0, float(acc))
    search_radius = int(max(800.0, min(2500.0, 2.5 * acc)))
    prior_sigma = max(150.0, min(1500.0, 1.5 * acc))
    location = (float(lat), float(lng))
    sources_seen: list[str] = []
    started_resolve = time.perf_counter()

    alias_task = asyncio.create_task(get_aliases_near(lat, lng, search_radius))
    community_task = asyncio.create_task(community.nearby(lat, lng, search_radius, caller))
    index_started = time.perf_counter()
    gaz: Optional[Gazetteer] = None
    local_index: Optional[dict[str, Any]] = None
    if use_fixture:
        fixture_elements = load_fixture_candidates()
        gaz = gazetteer_for(("fixture", len(fixture_elements)), fixture_elements, "fixture")
        local_index = {"source": "fixture", "elements": fixture_elements, "age_s": 0.0}
    else:
        local_index = await get_local_index(lat, lng, wait_s=local_wait_s)
        if local_index:
            center = local_index.get("center") or {}
            key = (
                "index", round(float(center.get("lat", lat)), 5), round(float(center.get("lng", lng)), 5),
                len(local_index.get("elements", [])),
            )
            gaz = gazetteer_for(key, local_index.get("elements", []), local_index.get("source", "index"))
    if trace is not None:
        trace.append({
            "step": "local_index",
            "ms": round((time.perf_counter() - index_started) * 1000, 1),
            "detail": (
                f"{len(gaz)} named place(s) from {gaz.source}" if gaz else "no warm neighbourhood index"
            ),
            "data": {
                "source": gaz.source if gaz else "none",
                "age_s": round(float(local_index.get("age_s", 0.0)), 1) if local_index else None,
                "feature_count": len(gaz) if gaz else 0,
                "road_count": len(gaz.road_ways) if gaz else 0,
                "build_ms": gaz.build_ms if gaz else None,
                "waited_s": local_wait_s,
            },
        })
    try:
        memory_aliases = await alias_task
    except Exception as exc:  # memory must never break resolution
        logger.warning("Alias memory lookup failed (%s)", type(exc).__name__)
        memory_aliases = []
    try:
        community_rows = await community_task
    except Exception as exc:  # our own layer must never break resolution either
        logger.warning("Community landmark lookup failed (%s)", type(exc).__name__)
        community_rows = []

    def make_candidate(
        elem: dict,
        quality: float,
        source: str,
        category: Optional[str],
        road_ways: list[dict],
        entrances: list[dict],
    ) -> Optional[dict[str, Any]]:
        tags = elem.get("tags", {})
        center = _candidate_lat_lng(elem)
        if center is None:
            return None
        anchor, road_point = _candidate_anchor(elem, road_ways, entrances, location)
        if anchor is None:
            return None
        distance_m = haversine(location[0], location[1], anchor[0], anchor[1])
        if distance_m > search_radius + 250.0:
            return None
        category_match = _matches_category(tags, category)
        category_factor = _category_factor(tags, category)
        prior = math.exp(-distance_m / prior_sigma)
        identity = quality * category_factor
        names = element_names(elem)
        return {
            "name": names[0] if names else (category or "nearby place"),
            "lat": anchor[0],
            "lng": anchor[1],
            "center_lat": center[0],
            "center_lng": center[1],
            "dist_m": distance_m,
            "identity": identity,
            "prior": prior,
            # `score` keeps its old meaning for the UI: the ranking score.
            "score": identity * prior,
            "fuzzy": quality,
            "score_components": {
                "name_similarity": round(quality, 4),
                "category_match": category_match,
                "category_factor": round(category_factor, 4),
                "identity": round(identity, 4),
                "proximity": round(prior, 4),
                "proximity_scale_m": round(prior_sigma, 1),
                "distance_m": round(distance_m, 1),
                "combined_score": round(identity * prior, 4),
            },
            "source": source,
            "elem": elem,
            "road_point": road_point,
            "road_ways": road_ways,
        }

    def score_pool(
        elements: list[dict],
        source: str,
        queries: list[str],
        category: Optional[str],
        colour_only: bool,
        road_ways: list[dict],
        entrances: list[dict],
        idf: Optional[dict[str, float]] = None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for elem in elements:
            tags = elem.get("tags", {})
            if elem.get("type") == "way" and tags.get("highway"):
                continue
            if queries:
                names = element_names(elem)
                if not names:
                    continue
                quality = max(name_quality(q, names, idf) for q in queries)
                if quality < _MIN_NAME_QUALITY:
                    continue
            else:
                if not _matches_category(tags, category):
                    continue
                quality = 0.85 if colour_only else 0.8
            candidate = make_candidate(elem, quality, source, category, road_ways, entrances)
            if candidate:
                out.append(candidate)
        return out

    async def candidates_for(landmark_index: int, lm: dict) -> dict[str, Any]:
        spoken_text = str(lm.get("text", "")).strip()
        name_query = str(lm.get("name_query") or "").strip() or None
        latin_name_query = str(lm.get("name_query_latin") or "").strip() or None
        category = lm.get("category")
        hints = lm.get("hints") or {}
        colour_only = bool(hints.get("color") and not name_query)
        # The Latin form is a transliteration of the name; without a name ("neela mandir") search by category.
        queries = [q for q in dict.fromkeys([name_query, latin_name_query]) if q] if name_query else []
        category_tags = _category_tags(category)
        pool: list[dict[str, Any]] = []
        road_ways: list[dict] = gaz.road_ways if gaz else []
        stage = "local"

        if gaz:
            if queries:
                for elem, quality in gaz.lookup(queries):
                    if quality < _MIN_NAME_QUALITY:
                        continue
                    cand = make_candidate(elem, quality, gaz.source, category, gaz.road_ways, gaz.entrances)
                    if cand:
                        pool.append(cand)
            elif category:
                pool.extend(score_pool(
                    gaz.by_category(lambda tags: _matches_category(tags, category)),
                    gaz.source, [], category, colour_only, gaz.road_ways, gaz.entrances,
                ))

        # Our own landmarks (local stalls and gates that OpenStreetMap does not have).
        if name_query:
            for row in community_rows:
                quality = max(name_quality(q, [row["name_raw"]]) for q in [*queries, spoken_text] if q)
                if quality < _MIN_COMMUNITY_QUALITY:
                    continue
                trusted = row["status"] == "trusted"
                identity = quality * (1.0 if trusted else 0.9)
                distance_m = haversine(lat, lng, row["lat"], row["lng"])
                prior = math.exp(-distance_m / prior_sigma)
                pool.append({
                    "name": row["name_raw"], "lat": row["lat"], "lng": row["lng"],
                    "center_lat": row["lat"], "center_lng": row["lng"], "dist_m": distance_m,
                    "identity": identity, "prior": prior, "score": identity * prior, "fuzzy": quality,
                    "score_components": {
                        "name_similarity": round(quality, 4), "category_match": None,
                        "identity": round(identity, 4), "confirmations": row["n_obs"], "trusted": trusted,
                        "proximity": round(prior, 4), "distance_m": round(distance_m, 1),
                        "combined_score": round(identity * prior, 4),
                    },
                    "source": "community", "elem": {"tags": {"name": row["name_raw"]}},
                    "road_point": None, "road_ways": [],
                })

        best_identity = max((c["identity"] for c in pool), default=0.0)
        need_network = not use_fixture and (gaz is None or (bool(queries) and best_identity < _LOCAL_GOOD_IDENTITY))
        if need_network:
            stage = "network"
            overpass_args: dict[str, Any] = {"use_fixture": use_fixture, "trace": trace}
            search_args: dict[str, Any] = {"lat": lat, "lng": lng, "radius_m": search_radius, "trace": trace}
            if deadline is not None:
                overpass_args["deadline"] = deadline
                search_args["deadline"] = deadline
            tasks: list[tuple[str, Any]] = [(
                "overpass",
                fetch_landmark_candidates(lat, lng, search_radius, name_query, category_tags, **overpass_args),
            )]
            photon_query = latin_name_query or name_query or (spoken_text if not category else None)
            if photon_query:
                tasks.append(("photon", search_photon(photon_query, limit=30, **search_args)))
            results = await asyncio.gather(*(t for _, t in tasks), return_exceptions=True)
            fetched_any = False
            for (service, _), result in zip(tasks, results):
                if isinstance(result, BaseException):
                    sources_seen.append("unavailable" if service == "overpass" else service)
                    continue
                if service == "overpass":
                    elements, source = result
                else:
                    elements, source = result, service
                sources_seen.append(source)
                roads = _road_ways(elements) if service == "overpass" else []
                entrances = [e for e in elements if e.get("tags", {}).get("entrance")] if service == "overpass" else []
                if roads and not road_ways:
                    road_ways = roads
                scored = score_pool(elements, source, queries, category, colour_only, roads or road_ways, entrances)
                fetched_any = fetched_any or bool(scored)
                pool.extend(scored)
            if not fetched_any and photon_query:
                stage = "network+nominatim"
                try:
                    nominatim = await search_nominatim(photon_query, **search_args)
                except Exception:
                    nominatim = []
                sources_seen.append("nominatim")
                pool.extend(score_pool(nominatim, "nominatim", queries, category, colour_only, road_ways, []))

        # Confirmed customer memory: aliases people actually used here.
        alias_query = name_query or spoken_text
        for alias in memory_aliases:
            quality = name_quality(alias_query, [alias["alias_raw"]]) if alias_query else 0.0
            if quality < 0.7:
                continue
            boost = min(1.0, 0.8 + 0.05 * int(alias.get("confirmations", 1)))
            distance_m = haversine(lat, lng, alias["lat"], alias["lng"])
            prior = math.exp(-distance_m / prior_sigma)
            identity = quality * boost
            pool.append({
                "name": alias["alias_raw"], "lat": alias["lat"], "lng": alias["lng"],
                "center_lat": alias["lat"], "center_lng": alias["lng"], "dist_m": distance_m,
                "identity": identity, "prior": prior, "score": identity * prior, "fuzzy": quality,
                "score_components": {
                    "name_similarity": round(quality, 4), "category_match": None,
                    "identity": round(identity, 4), "confirmations": alias.get("confirmations", 1),
                    "proximity": round(prior, 4), "distance_m": round(distance_m, 1),
                    "combined_score": round(identity * prior, 4),
                },
                "source": "memory", "elem": {"tags": {"name": alias["alias_raw"]}},
                "road_point": None, "road_ways": [],
            })

        # One representative per physical place (same normalised name within 25 m).
        deduped: list[dict[str, Any]] = []
        for cand in sorted(pool, key=lambda c: c["score"], reverse=True):
            if any(
                _normalise_name(cand["name"]) == _normalise_name(kept["name"])
                and haversine(cand["lat"], cand["lng"], kept["lat"], kept["lng"]) < 25.0
                for kept in deduped
            ):
                continue
            deduped.append(cand)

        if trace is not None:
            trace.append({
                "step": "candidate_ranking",
                "ms": 0.0,
                "detail": f"{len(deduped)} candidate(s) for {spoken_text} ({stage})",
                "data": {
                    "landmark": spoken_text,
                    "query": name_query,
                    "category": category,
                    "stage": stage,
                    "radius_m": search_radius,
                    "sources": sorted({c["source"] for c in deduped}),
                    "candidates": [
                        {
                            "name": c["name"], "lat": c["lat"], "lng": c["lng"], "source": c["source"],
                            "score": round(c["score"], 4), "score_components": c["score_components"],
                        }
                        for c in deduped[:8]
                    ],
                },
            })
        return {"landmark": lm, "considered": deduped, "road_ways": road_ways, "index": landmark_index}

    retrieval_started = time.perf_counter()
    per_landmark = await asyncio.gather(*(candidates_for(i, lm) for i, lm in enumerate(parsed[:4])))
    retrieval_ms = round((time.perf_counter() - retrieval_started) * 1000, 1)
    if trace is not None:
        trace.append({
            "step": "query_plan",
            "ms": retrieval_ms,
            "detail": f"{len(per_landmark)} landmark(s) looked up concurrently",
            "data": {
                "radius_m": search_radius,
                "prior_sigma_m": round(prior_sigma, 1),
                "local_index": bool(gaz),
                "sources": sorted(set(sources_seen)),
            },
        })

    matched_landmarks = [item for item in per_landmark if item["considered"]]
    all_considered = [c for item in per_landmark for c in item["considered"]]
    candidate_sources = sorted({c["source"] for c in all_considered})
    source_summary = _source_summary(
        sources_seen + ([gaz.source] if gaz and any(c["source"] == gaz.source for c in all_considered) else []),
        all_considered,
    )

    if not matched_landmarks:
        if has_gps and acc <= 30:
            pin_lat, pin_lng = location
            try:
                digipin = format_digipin(encode_digipin(pin_lat, pin_lng))
            except Exception:
                digipin = "N/A"
            if trace is not None:
                trace.append({
                    "step": "final_pin", "ms": 0.0,
                    "detail": f"teach: {pin_lat:.6f}, {pin_lng:.6f}",
                    "data": {"pin": {"lat": pin_lat, "lng": pin_lng, "radius_m": int(acc)}, "digipin": digipin},
                })
            return {
                "status": "teach",
                "pin": {"lat": pin_lat, "lng": pin_lng, "radius_m": int(acc)},
                "digipin": digipin, "confidence": 0.0, "parsed": parsed,
                "candidates": [], "constraints": [], "alternatives": [],
                "chosen_candidate": None, "relation_phrase": "",
                "readback": {"text": build_readback([], lang), "lang": lang, "roman": build_readback_roman([], lang)},
                "overpass_source": source_summary, "candidate_sources": candidate_sources,
                "using_demo_data": bool(use_fixture),
            }
        result = _no_match_response(lang, reason="no_match")
        result.update({
            "overpass_source": source_summary, "candidate_sources": candidate_sources,
            "using_demo_data": bool(use_fixture), "alternatives": [],
        })
        if trace is not None:
            trace.append({"step": "final_pin", "ms": 0.0, "detail": "no matching place"})
        return result

    # ---- Joint solve across landmarks ---------------------------------------------
    geometry_started = time.perf_counter()
    solutions = _joint_solve(matched_landmarks, has_gps)
    best = solutions[0]
    rival = next(
        (s for s in solutions[1:] if haversine(s["pin"][0], s["pin"][1], best["pin"][0], best["pin"][1]) > 60.0),
        None,
    )
    margin_j = (best["J"] - rival["J"]) if rival else float("inf")
    if trace is not None:
        trace.append({
            "step": "geometry",
            "ms": round((time.perf_counter() - geometry_started) * 1000, 1),
            "detail": f"joint solve over {len(solutions)} combination(s)",
            "data": {
                "matched_landmarks": len(matched_landmarks),
                "combinations_checked": len(solutions),
                "margin_log": None if rival is None else round(margin_j, 3),
            },
        })

    chosen = best["choice"]
    pin_lat, pin_lng = best["pin"]
    identity = math.exp(sum(math.log(max(1e-6, c["identity"])) for c in chosen) / len(chosen))
    margin_term = 1.0 if rival is None else 1.0 - math.exp(-max(0.0, margin_j) / 0.7)
    if has_gps:
        plausible_m = 2.5 * max(acc, 80.0)
        gps_gap = haversine(lat, lng, pin_lat, pin_lng)
        plausibility = math.exp(-max(0.0, gps_gap - plausible_m) / plausible_m)
    else:
        plausibility = 1.0
    agreement = best["agreement"]
    confidence = identity * (0.45 + 0.55 * margin_term) * plausibility * (0.7 + 0.3 * agreement)
    confidence = round(min(1.0, max(0.0, confidence)), 3)
    radius_m = int(max(10, min(60, best["radius_m"])))

    alternatives_out = []
    seen_alt: list[tuple[float, float]] = [(pin_lat, pin_lng)]
    for sol in solutions[1:]:
        lead = sol["choice"][0]
        if any(haversine(lead["lat"], lead["lng"], p[0], p[1]) < 60.0 for p in seen_alt):
            continue
        seen_alt.append((lead["lat"], lead["lng"]))
        alternatives_out.append({
            "name": lead["name"], "lat": lead["lat"], "lng": lead["lng"],
            "distance_m": round(lead.get("dist_m", 0.0), 1) if has_gps else None,
            "score": round(lead["score"], 4), "source": lead["source"],
        })
        if len(alternatives_out) >= 3:
            break

    # Ask the customer only when two places fit the words about equally well and
    # distance cannot separate them (two "Hari Sweets" branches). If one name fits
    # clearly better, it wins; the margin still lowers confidence.
    ambiguous = (
        rival is not None
        and margin_j < _AMBIGUITY_MARGIN
        and min(c["identity"] for c in rival["choice"]) >= min(c["identity"] for c in chosen) - _SAME_NAME_DELTA
    )
    if ambiguous:
        first_rival = rival["choice"][0]
        first_best = chosen[0]
        if trace is not None:
            trace.append({
                "step": "chosen_candidate", "ms": 0.0, "detail": "customer disambiguation required",
                "data": {
                    "options": [
                        {k: v for k, v in c.items() if k not in ("elem", "road_ways", "road_point")}
                        for c in (first_best, first_rival)
                    ],
                    "distance_apart_m": round(haversine(best["pin"][0], best["pin"][1], rival["pin"][0], rival["pin"][1]), 1),
                    "margin_log": round(margin_j, 3),
                },
            })
        response = _disambiguation_response(
            matched_landmarks[0]["landmark"], [first_best, first_rival],
            first_best.get("road_ways") or matched_landmarks[0]["road_ways"], lang, location,
        )
        response.update({
            "parsed": parsed,
            "overpass_source": source_summary,
            "candidate_sources": candidate_sources,
            "using_demo_data": bool(use_fixture),
            "alternatives": alternatives_out,
            "provisional_pin": {"lat": pin_lat, "lng": pin_lng, "radius_m": radius_m},
            "confidence": confidence,
        })
        return response

    try:
        digipin = format_digipin(encode_digipin(pin_lat, pin_lng))
    except Exception as exc:
        logger.warning("DIGIPIN encode failed: %s", exc)
        digipin = "N/A"

    matched_for_readback = [
        {"landmark": item["landmark"], "best": cand}
        for item, cand in zip(matched_landmarks, chosen)
    ]
    readback_text = build_readback(matched_for_readback, lang)
    readback_roman = build_readback_roman(matched_for_readback, lang)
    chosen_ids = {id(c) for c in chosen}
    candidates_out = [
        {
            "name": c["name"], "lat": c["lat"], "lng": c["lng"], "score": round(c["score"], 4),
            "source": c["source"], "distance_m": round(c.get("dist_m", 0.0), 1),
            "score_components": c["score_components"], "chosen": id(c) in chosen_ids,
        }
        for item in matched_landmarks
        for c in item["considered"][:_TOP_K]
    ]
    constraints_out = [
        {"lat": h["lat"], "lng": h["lng"], "kind": h["kind"], "landmark": h.get("landmark_name")}
        for h in best["hypotheses"]
    ]
    relation_phrase = ", ".join(
        f"{cand['name']} {item['landmark']['relation']}" for item, cand in zip(matched_landmarks, chosen)
    )
    chosen_candidate = chosen[0]
    status = "ok" if confidence >= _OK_CONFIDENCE else "low_confidence"
    if trace is not None:
        trace.append({
            "step": "chosen_candidate", "ms": 0.0, "detail": chosen_candidate["name"],
            "data": {
                "landmark": matched_landmarks[0]["landmark"].get("text"),
                "chosen": {
                    "name": chosen_candidate["name"], "lat": chosen_candidate["lat"],
                    "lng": chosen_candidate["lng"], "score": round(chosen_candidate["score"], 4),
                    "source": chosen_candidate["source"], "score_components": chosen_candidate["score_components"],
                },
            },
        })
        trace.append({
            "step": "final_pin", "ms": round((time.perf_counter() - started_resolve) * 1000, 1),
            "detail": f"{status}: {pin_lat:.6f}, {pin_lng:.6f}",
            "data": {
                "pin": {"lat": pin_lat, "lng": pin_lng, "radius_m": radius_m},
                "digipin": digipin,
                "confidence": confidence,
                "confidence_parts": {
                    "identity": round(identity, 3), "margin": round(margin_term, 3),
                    "plausibility": round(plausibility, 3), "agreement": round(agreement, 3),
                },
                "chosen_candidate": {
                    "name": chosen_candidate["name"], "lat": chosen_candidate["lat"],
                    "lng": chosen_candidate["lng"], "score": round(chosen_candidate["score"], 4),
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
        "alternatives": alternatives_out,
        "chosen_candidate": {
            "name": chosen_candidate["name"], "lat": chosen_candidate["lat"], "lng": chosen_candidate["lng"],
            "score": round(chosen_candidate["score"], 4), "source": chosen_candidate["source"],
        },
        "relation_phrase": relation_phrase,
        "readback": {"text": readback_text, "lang": lang, "roman": readback_roman},
        "overpass_source": source_summary,
        "candidate_sources": candidate_sources,
        "using_demo_data": bool(use_fixture),
    }


_MIN_NAME_QUALITY = 0.6
_MIN_COMMUNITY_QUALITY = 0.75
_LOCAL_GOOD_IDENTITY = 0.8
_OK_CONFIDENCE = 0.6
_AMBIGUITY_MARGIN = 0.7
_SAME_NAME_DELTA = 0.08
_TOP_K = 5
_PAIR_FREE_M = 150.0


def _joint_solve(matched_landmarks: list[dict[str, Any]], has_gps: bool) -> list[dict[str, Any]]:
    """Score every combination of top-K candidates per landmark; best first.

    J = sum(log identity) + sum(log prior) + pairwise compactness. Landmarks named
    in one sentence are close to each other, which pins down the right branch even
    when GPS is poor. The pin itself comes only from the landmark relations.
    """
    pools = [item["considered"][:_TOP_K] for item in matched_landmarks[:3]]
    solutions: list[dict[str, Any]] = []
    for choice in product(*pools):
        j = sum(math.log(max(1e-6, c["identity"])) for c in choice)
        if has_gps:
            j += sum(math.log(max(1e-9, c["prior"])) for c in choice)
        agreement = 1.0
        for i in range(len(choice)):
            for k in range(i + 1, len(choice)):
                d = haversine(choice[i]["lat"], choice[i]["lng"], choice[k]["lat"], choice[k]["lng"])
                excess = max(0.0, d - _PAIR_FREE_M)
                j -= excess / 100.0
                agreement = min(agreement, math.exp(-excess / 150.0))
        hyp_lists = []
        for item, cand in zip(matched_landmarks, choice):
            hypos = constraint_hypotheses(
                cand["lat"], cand["lng"], cand.get("road_point"), item["landmark"].get("relation", "near"),
            )
            for h in hypos:
                h["match_score"] = cand["identity"]
                h["landmark_name"] = cand["name"]
            hyp_lists.append(hypos)
        best_pin, best_res, best_hypos = None, float("inf"), ()
        for combo in product(*hyp_lists):
            points = [(h["lat"], h["lng"]) for h in combo]
            weights = [h["match_score"] / (h["sigma"] ** 2) for h in combo]
            pin = weighted_mean_point(points, weights)
            residual = compute_residual(pin, points, weights) if len(points) > 1 else 0.0
            if residual < best_res:
                best_pin, best_res, best_hypos = pin, residual, combo
        sigma = max(h["sigma"] for h in best_hypos) if best_hypos else 40.0
        spread = math.sqrt(best_res) if best_res > 0 else 0.0
        solutions.append({
            "J": j,
            "choice": choice,
            "pin": best_pin,
            "hypotheses": list(best_hypos),
            "agreement": agreement,
            "radius_m": max(sigma * 0.5, spread),
        })
    solutions.sort(key=lambda s: s["J"], reverse=True)
    return solutions


def _source_summary(sources_seen: list[str], candidates: list[dict[str, Any]]) -> str:
    """Report the source that actually served matching candidates."""
    candidate_sources = {str(candidate.get("source")) for candidate in candidates}
    for source in ("community", "index", "cache", "live", "cached", "photon", "nominatim", "fixture", "memory"):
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
