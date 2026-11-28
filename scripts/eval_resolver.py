#!/usr/bin/env python3
"""Refresh and replay a 20-case location-resolver evaluation from live OSM data.

Use --refresh-live to search Photon (an OSM-based geocoder) and update both the
git-ignored raw cache and the checked-in deterministic case/snapshot copies.
Without it, the script replays the checked-in copies and never uses the network.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "backend" / "tests" / "fixtures" / "resolver_eval"
CACHE_DIR = ROOT / ".cache" / "resolver_eval"
CASE_FILE = FIXTURE_DIR / "cases.json"
PHOTON_URL = "https://photon.komoot.io/api/"
sys.path.insert(0, str(ROOT))

# Evaluation-only sample regions. These coordinates select search areas; they
# are not defaults used by the application.
AREAS = [
    {"id": "bengaluru_cbd", "name": "Bengaluru CBD", "lat": 12.9768, "lng": 77.5901},
    {"id": "delhi_central", "name": "Delhi central", "lat": 28.6328, "lng": 77.2197},
    {"id": "pune_central", "name": "Pune central", "lat": 18.5204, "lng": 73.8567},
]

CATEGORIES = [
    {"id": "bank", "query": "bank", "spoken": "bank"},
    {"id": "hospital", "query": "hospital", "spoken": "hospital"},
    {"id": "pharmacy", "query": "pharmacy", "spoken": "pharmacy"},
    {"id": "school", "query": "school", "spoken": "school"},
    {"id": "place_of_worship", "query": "temple", "spoken": "temple"},
    {"id": "fuel_station", "query": "petrol pump", "spoken": "petrol pump"},
    {"id": "restaurant", "query": "restaurant", "spoken": "restaurant"},
    {"id": "bus_stop", "query": "bus station", "spoken": "bus station"},
]
LANGUAGES = ("hi", "en", "mr", "ta")
GPS_NOISE_METRES = (0, 50, 150, 400)
BEARINGS = (0, 90, 180, 270)
MAX_CASES = 20


def _distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    from backend.app.geo import haversine
    return haversine(a[0], a[1], b[0], b[1])


def _phrase(name: str, category_word: str, lang: str) -> str:
    if lang == "hi":
        return f"{name} {category_word} ke paas"
    if lang == "mr":
        return f"{name} {category_word} च्या जवळ"
    if lang == "ta":
        return f"{name} {category_word} அருகில்"
    return f"near {name} {category_word}"


def _matches_category(props: dict[str, Any], category: dict[str, Any]) -> bool:
    key = str(props.get("osm_key", "")).lower()
    value = str(props.get("osm_value", "")).lower()
    return any(
        str(key_name).lower() == key and str(tag_value).lower() == value
        for tag in category["tags"]
        for key_name, tag_value in tag.items()
    )


def _as_osm_element(feature: dict[str, Any]) -> dict[str, Any]:
    props = feature.get("properties") or {}
    coordinates = (feature.get("geometry") or {}).get("coordinates") or []
    if len(coordinates) < 2:
        raise ValueError("Photon feature has no point geometry")
    tags: dict[str, str] = {}
    for source, target in (
        ("name", "name"), ("brand", "brand"), ("operator", "operator"),
        ("alt_name", "alt_name"), ("short_name", "short_name"),
    ):
        if props.get(source):
            tags[target] = str(props[source])
    if props.get("osm_key") and props.get("osm_value"):
        tags[str(props["osm_key"])] = str(props["osm_value"])
    for tag_key in ("name:en", "name:hi", "name:mr", "name:ta"):
        if props.get(tag_key):
            tags[tag_key] = str(props[tag_key])
    osm_type = {"N": "node", "W": "way", "R": "relation"}.get(str(props.get("osm_type", "N")).upper(), "node")
    element = {
        "type": osm_type,
        "id": props.get("osm_id"),
        "tags": tags,
    }
    if osm_type == "node":
        element.update({"lat": float(coordinates[1]), "lon": float(coordinates[0])})
    else:
        element["center"] = {"lat": float(coordinates[1]), "lon": float(coordinates[0])}
    return element


def _load_lexicon() -> dict[str, Any]:
    with (ROOT / "backend" / "app" / "lexicon.json").open(encoding="utf-8") as f:
        return json.load(f)["categories"]


def _has_distinctive_name(name: str) -> bool:
    from backend.app.resolver import _normalise_name
    return bool(_normalise_name(name))


def _fetch_live_cases() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    lexicon = _load_lexicon()
    for item in CATEGORIES:
        item["tags"] = lexicon[item["id"]]["osm_tags"]

    raw_cache = CACHE_DIR / "photon"
    raw_cache.mkdir(parents=True, exist_ok=True)
    selected: list[dict[str, Any]] = []
    snapshots: dict[str, dict[str, Any]] = {}
    seen_osm_ids: set[tuple[str, str]] = set()
    headers = {
        "User-Agent": "PataBoloResolverEvaluation/1.0 (OpenStreetMap data evaluation)",
        "Accept": "application/json",
    }

    with httpx.Client(timeout=15.0, headers=headers) as client:
        request_count = 0
        for area in AREAS:
            for category in CATEGORIES:
                cache_file = raw_cache / f"{area['id']}-{category['id']}.json"
                params = {
                    "q": category["query"],
                    "lat": area["lat"],
                    "lon": area["lng"],
                    "limit": 30,
                }
                response = client.get(PHOTON_URL, params=params)
                response.raise_for_status()
                raw = response.json()
                cache_file.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                request_count += 1
                if request_count < len(AREAS) * len(CATEGORIES):
                    time.sleep(1.05)

                candidates = []
                for feature in raw.get("features", []):
                    props = feature.get("properties") or {}
                    if (
                        not props.get("name")
                        or not _has_distinctive_name(str(props["name"]))
                        or not _matches_category(props, category)
                    ):
                        continue
                    try:
                        element = _as_osm_element(feature)
                    except ValueError:
                        continue
                    point = (
                        (element["lat"], element["lon"])
                        if "lat" in element
                        else (element["center"]["lat"], element["center"]["lon"])
                    )
                    if _distance_m((area["lat"], area["lng"]), point) > 5000:
                        continue
                    osm_id_key = (str(props.get("osm_type", "N")), str(props.get("osm_id", "")))
                    if osm_id_key in seen_osm_ids:
                        continue
                    candidates.append((element, props, feature, osm_id_key))

                if not candidates:
                    continue
                element, props, feature, osm_id_key = candidates[0]
                point = (
                    (element["lat"], element["lon"])
                    if "lat" in element
                    else (element["center"]["lat"], element["center"]["lon"])
                )
                seen_osm_ids.add(osm_id_key)
                case_id = f"{len(selected) + 1:02d}-{area['id']}-{category['id']}"
                lang = LANGUAGES[len(selected) % len(LANGUAGES)]
                name = str(props["name"]).strip()
                selected.append({
                    "id": case_id,
                    "area": area["name"],
                    "area_id": area["id"],
                    "language": lang,
                    "transcript": _phrase(name, category["spoken"], lang),
                    "landmark_name": name,
                    "category": category["id"],
                    "true_location": {"lat": point[0], "lng": point[1]},
                    "osm_ref": {
                        "type": props.get("osm_type"),
                        "id": props.get("osm_id"),
                        "url": f"https://www.openstreetmap.org/{ {'N': 'node', 'W': 'way', 'R': 'relation'}.get(str(props.get('osm_type', 'N')).upper(), 'node') }/{props.get('osm_id')}",
                    },
                    "snapshot": f"{case_id}.json",
                })
                snapshots[case_id] = {
                    "source": "photon_live_osm",
                    "queried_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "query": params,
                    "features": [item[2] for item in candidates],
                    "elements": [item[0] for item in candidates],
                }
                if len(selected) >= MAX_CASES:
                    break
            if len(selected) >= MAX_CASES:
                break

    if len(selected) < MAX_CASES:
        raise RuntimeError(f"Only found {len(selected)} categorized places; {MAX_CASES} are required")
    return selected, snapshots


def _load_copies() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    with CASE_FILE.open(encoding="utf-8") as f:
        cases = json.load(f)
    snapshots = {}
    for case in cases:
        path = FIXTURE_DIR / case["snapshot"]
        with path.open(encoding="utf-8") as f:
            snapshots[case["id"]] = json.load(f)
    return cases, snapshots


def _write_copies(cases: list[dict[str, Any]], snapshots: dict[str, dict[str, Any]]) -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    expected_snapshots = {case["snapshot"] for case in cases}
    for path in FIXTURE_DIR.glob("*.json"):
        if path.name != CASE_FILE.name and path.name not in expected_snapshots:
            path.unlink()
    CASE_FILE.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for case in cases:
        snapshot = snapshots[case["id"]]
        (FIXTURE_DIR / case["snapshot"]).write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )


def _set_gps_noise(lat: float, lng: float, distance_m: int, bearing_deg: float) -> tuple[float, float]:
    from backend.app.geo import destination
    if distance_m == 0:
        return lat, lng
    return destination(lat, lng, bearing_deg, distance_m)


async def _run_case_samples(cases: list[dict[str, Any]], snapshots: dict[str, dict[str, Any]]) -> dict[str, Any]:
    from backend.app.parser import parse_transcript
    from backend.app.resolver import resolve_location
    import backend.app.resolver as resolver

    errors: list[float] = []
    successes = 0
    ambiguous = 0
    sources: Counter[str] = Counter()
    failures: list[dict[str, Any]] = []

    for case in cases:
        snapshot_elements = snapshots[case["id"]]["elements"]

        async def fetch_snapshot(lat, lng, radius, name_query, category_tags, use_fixture=False, trace=None):
            if trace is not None:
                trace.append({
                    "step": "query",
                    "ms": 0.0,
                    "detail": "deterministic copy of live OSM data",
                    "data": {
                        "service": "overpass",
                        "radius_m": radius,
                        "filters": {"name_query": name_query, "category_tags": category_tags},
                        "count_returned": len(snapshot_elements),
                        "cap_hit": False,
                        "timeout": False,
                        "source": "live",
                    },
                })
            return snapshot_elements, "live"

        async def no_geocoder_results(*args, **kwargs):
            return []

        old_fetch, old_photon, old_nominatim = (
            resolver.fetch_landmark_candidates,
            resolver.search_photon,
            resolver.search_nominatim,
        )
        resolver.fetch_landmark_candidates = fetch_snapshot
        resolver.search_photon = no_geocoder_results
        resolver.search_nominatim = no_geocoder_results
        try:
            parsed = parse_transcript(case["transcript"], case["language"])
            if not parsed:
                raise AssertionError(f"Parser returned no landmarks for {case['id']}: {case['transcript']}")
            for noise_index, noise_m in enumerate(GPS_NOISE_METRES):
                bearing_deg = BEARINGS[noise_index]
                true = case["true_location"]
                noisy_lat, noisy_lng = _set_gps_noise(true["lat"], true["lng"], noise_m, bearing_deg)
                result = await resolve_location(
                    parsed=parsed,
                    gps={"lat": noisy_lat, "lng": noisy_lng, "acc": max(15.0, float(noise_m))},
                    lang=case["language"],
                    whisper=False,
                    area_hint=None,
                    use_fixture=False,
                )
                sources[result.get("overpass_source", "none")] += 1
                if result.get("status") == "ambiguous":
                    ambiguous += 1
                if not result.get("pin"):
                    error_m = float("inf")
                else:
                    error_m = _distance_m(
                        (true["lat"], true["lng"]),
                        (result["pin"]["lat"], result["pin"]["lng"]),
                    )
                errors.append(error_m)
                if error_m <= 30:
                    successes += 1
                else:
                    failures.append({
                        "case": case["id"],
                        "noise_m": noise_m,
                        "error_m": None if error_m == float("inf") else round(error_m, 1),
                        "status": result.get("status"),
                        "parsed": parsed,
                    })
        finally:
            resolver.fetch_landmark_candidates = old_fetch
            resolver.search_photon = old_photon
            resolver.search_nominatim = old_nominatim

    finite_errors = [error for error in errors if error != float("inf")]
    return {
        "cases": len(cases),
        "samples": len(errors),
        "noise_m": list(GPS_NOISE_METRES),
        "success_within_30m": successes,
        "success_rate": round(successes / len(errors), 4) if errors else 0.0,
        "median_error_m": round(statistics.median(finite_errors), 1) if finite_errors else None,
        "p95_error_m": round(sorted(finite_errors)[min(len(finite_errors) - 1, int(0.95 * len(finite_errors)))], 1) if finite_errors else None,
        "max_error_m": round(max(finite_errors), 1) if finite_errors else None,
        "ambiguous_samples": ambiguous,
        "sources": dict(sources),
        "failures": failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-live", action="store_true", help="Download current OSM-backed Photon results and replace deterministic copies")
    parser.add_argument("--json", action="store_true", help="Print full JSON metrics")
    args = parser.parse_args()

    if args.refresh_live:
        try:
            cases, snapshots = _fetch_live_cases()
        except (httpx.HTTPError, RuntimeError) as exc:
            print(f"Live refresh failed: {exc}", file=sys.stderr)
            return 2
        _write_copies(cases, snapshots)
        print(f"Refreshed {len(cases)} cases from live OSM-backed Photon data; raw responses cached at {CACHE_DIR.relative_to(ROOT)}")

    try:
        cases, snapshots = _load_copies()
    except (OSError, json.JSONDecodeError) as exc:
        print(f"No deterministic resolver dataset is available: {exc}", file=sys.stderr)
        print("Run: python scripts/eval_resolver.py --refresh-live", file=sys.stderr)
        return 2

    metrics = asyncio.run(_run_case_samples(cases, snapshots))
    if args.json:
        print(json.dumps(metrics, ensure_ascii=False, indent=2))
    else:
        print(
            f"{metrics['success_within_30m']}/{metrics['samples']} within 30m "
            f"({metrics['success_rate']:.1%}); median {metrics['median_error_m']}m; "
            f"p95 {metrics['p95_error_m']}m; max {metrics['max_error_m']}m; "
            f"ambiguous {metrics['ambiguous_samples']}; sources {metrics['sources']}"
        )
        if metrics["failures"]:
            print(json.dumps(metrics["failures"], ensure_ascii=False, indent=2))
    return 0 if metrics["success_rate"] >= 0.90 else 1


if __name__ == "__main__":
    raise SystemExit(main())
