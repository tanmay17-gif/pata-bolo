"""
Pata Bolo – Overpass API & Nominatim client.
Fetches OSM candidates around a GPS fix.
Tries configurable mirrors in order with circuit breaker (3 failures -> skip 60 s),
outbound semaphore (2), caches Overpass 24 h and Nominatim 7 d.
Falls back to demo_overpass.json when all mirrors fail or DEMO_FIXTURE=1.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from backend.app.circuit_breaker import get_breaker
from backend.app.concurrency import QueueTimeoutError, acquire_with_timeout, overpass_semaphore, upstream_semaphore
from backend.app.config import settings
from backend.app.deadline import Deadline
from backend.app.metrics import metrics
from backend.app.osm_http import exception_message, request as osm_request, user_agent

logger = logging.getLogger(__name__)

_DEFAULT_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

_FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "demo_overpass.json"

# In-process caches: key → (timestamp, data)
_cache: dict[str, tuple[float, list]] = {}
_nominatim_cache: dict[str, tuple[float, Optional[tuple[float, float]]]] = {}
_photon_cache: dict[str, tuple[float, list[dict]]] = {}
_nominatim_search_cache: dict[str, tuple[float, list[dict]]] = {}
_OVERPASS_TTL = 86400        # 24 h
_NOMINATIM_TTL = 7 * 86400   # 7 d


def _overpass_mirrors() -> list[str]:
    if settings.overpass_urls:
        mirrors = [u.strip() for u in settings.overpass_urls.split(",") if u.strip()]
        if mirrors:
            return mirrors
    return _DEFAULT_MIRRORS


def _user_agent() -> str:
    return user_agent()


def _cache_key(lat: float, lng: float, radius: int) -> str:
    key = f"{lat:.3f},{lng:.3f},{radius}"
    return hashlib.md5(key.encode()).hexdigest()


def _landmark_cache_key(lat: float, lng: float, radius: int, name_query: Optional[str], category_tags: list[dict[str, str]]) -> str:
    key = json.dumps(
        [round(lat, 4), round(lng, 4), radius, name_query or "", category_tags],
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _name_regex(name_query: str) -> str:
    """Build a tolerant OSM tag-value regex for spaces and common separators."""
    terms = [term for term in re.split(r"[\s.'’\-]+", name_query.strip()) if term]
    if not terms:
        return ""
    separator = r"[[:space:]'’.-]*"
    return separator.join(terms)


def _landmark_query(
    lat: float,
    lng: float,
    radius: int,
    name_query: Optional[str],
    category_tags: list[dict[str, str]],
) -> tuple[str, dict[str, Any]]:
    name_keys = ["name", "brand", "operator", "alt_name", "short_name", "name:en", "name:hi", "name:mr", "name:ta"]
    name_filter = ""
    name_pattern = _name_regex(name_query or "")
    if name_pattern:
        pattern_literal = json.dumps(name_pattern, ensure_ascii=False)
        key_literal = json.dumps("^({})$".format("|".join(re.escape(key) for key in name_keys)))
        name_filter = f"[~{key_literal}~{pattern_literal},i]"

    branches: list[str] = []
    if category_tags:
        for tag in category_tags:
            for key, value in tag.items():
                key_literal = json.dumps(key)
                value_literal = json.dumps(f"^{re.escape(value)}$")
                branches.append(
                    f"  nwr{ name_filter }[{key_literal}~{value_literal},i](around:{radius},{lat},{lng});"
                )
    else:
        branches.append(f"  nwr{ name_filter }(around:{radius},{lat},{lng});")

    # Include access points and roads so geometry can use entrances and the real street edge.
    branches.append(f'  node["entrance"](around:{radius},{lat},{lng});')
    branches.append(f'  way["highway"](around:{radius},{lat},{lng});')
    query = "\n".join([
        "[out:json][timeout:6];",
        "(",
        *branches,
        ");",
        "out center geom tags;",
    ])
    filters = {
        "name_fields": name_keys,
        "name_regex": name_pattern or None,
        "category_tags": category_tags,
        "entrance": True,
        "roads": True,
        "result_limit": None,
    }
    return query, filters


def _append_query_trace(
    trace: Optional[list[dict[str, Any]]],
    *,
    service: str,
    radius: Optional[int],
    filters: Any,
    count: int,
    cap_hit: bool,
    timeout: bool,
    source: Optional[str] = None,
    detail: Optional[str] = None,
    elapsed_ms: float = 0.0,
    extra: Optional[dict[str, Any]] = None,
) -> None:
    if trace is None:
        return
    data: dict[str, Any] = {
        "service": service,
        "radius_m": radius,
        "filters": filters,
        "count_returned": count,
        "cap_hit": cap_hit,
        "timeout": timeout,
    }
    if source:
        data["source"] = source
    if extra:
        data.update(extra)
    trace.append({
        "step": "query",
        "ms": round(elapsed_ms, 1),
        "detail": detail or f"{service} returned {count}",
        "data": data,
    })


async def _query_overpass_mirrors(
    query: str,
    *,
    radius: int,
    filters: Any,
    trace: Optional[list[dict[str, Any]]] = None,
    deadline: Optional[Deadline] = None,
    mirror_urls: Optional[list[str]] = None,
) -> tuple[list[dict], str, Optional[str]]:
    """Race healthy Overpass endpoints and return the first valid response."""
    mirrors = mirror_urls or _overpass_mirrors()
    queue: asyncio.Queue = asyncio.Queue()
    active: list[str] = []

    async def fetch_one(mirror: str) -> None:
        breaker = get_breaker(f"overpass:{mirror}")
        started = time.perf_counter()
        if deadline is not None and deadline.expired:
            await queue.put({"ok": False, "mirror": mirror, "deadline": True})
            return
        if breaker.is_open():
            await queue.put({"ok": False, "mirror": mirror, "open": True})
            return
        try:
            async with acquire_with_timeout(
                overpass_semaphore,
                timeout_s=deadline.timeout_for(3.0) if deadline else 3.0,
            ):
                response = await osm_request(
                    "overpass",
                    "POST",
                    mirror,
                    data={"data": query},
                    timeout=4.0,
                    deadline=deadline,
                    trace=trace,
                )
            elements = response.json().get("elements", [])
        except Exception as exc:
            if not isinstance(exc, QueueTimeoutError):
                breaker.record_failure()
                metrics.record_upstream_failure("overpass")
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            _append_query_trace(
                trace,
                service="overpass",
                radius=radius,
                filters=filters,
                count=0,
                cap_hit=False,
                timeout=isinstance(exc, (httpx.TimeoutException, TimeoutError, asyncio.TimeoutError)),
                detail=f"Overpass {mirror} failed: {type(exc).__name__}",
                elapsed_ms=(time.perf_counter() - started) * 1000,
                extra={
                    "mirror": mirror,
                    "http_status": status,
                    "error": type(exc).__name__,
                    "error_message": exception_message(exc),
                },
            )
            await queue.put({"ok": False, "mirror": mirror})
            return

        breaker.record_success()
        await queue.put({
            "ok": True,
            "mirror": mirror,
            "elements": elements,
            "http_status": response.status_code,
            "elapsed_ms": (time.perf_counter() - started) * 1000,
        })

    for mirror in mirrors:
        if get_breaker(f"overpass:{mirror}").is_open():
            _append_query_trace(
                trace,
                service="overpass",
                radius=radius,
                filters=filters,
                count=0,
                cap_hit=False,
                timeout=False,
                source="unavailable",
                detail=f"Overpass {mirror} circuit open",
                extra={"mirror": mirror, "circuit_open": True},
            )
            continue
        active.append(mirror)

    if not active:
        return [], "unavailable", None

    tasks = [asyncio.create_task(fetch_one(mirror)) for mirror in active]
    winner: Optional[dict[str, Any]] = None
    try:
        for _ in active:
            try:
                wait = deadline.remaining if deadline else 4.5
                if wait <= 0:
                    break
                outcome = await asyncio.wait_for(queue.get(), timeout=wait)
            except asyncio.TimeoutError:
                break
            if outcome.get("ok"):
                winner = outcome
                break
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    if winner is None:
        return [], "unavailable", None

    elements = winner["elements"]
    _append_query_trace(
        trace,
        service="overpass",
        radius=radius,
        filters=filters,
        count=len(elements),
        cap_hit=False,
        timeout=False,
        source="live",
        detail=f"Overpass {winner['mirror']} ({len(elements)} elements)",
        elapsed_ms=winner["elapsed_ms"],
        extra={"mirror": winner["mirror"], "http_status": winner["http_status"]},
    )
    return elements, "live", winner["mirror"]


def _load_fixture() -> list[dict]:
    if _FIXTURE_PATH.exists():
        with _FIXTURE_PATH.open(encoding="utf-8") as f:
            data = json.load(f)
            return data.get("elements", [])
    return []


def load_fixture_candidates() -> list[dict]:
    """Load the checked-in fixture for tests or an explicitly requested demo."""
    return _load_fixture()


def _neighborhood_query(lat: float, lng: float, radius_m: int) -> str:
    tagged_filter = r'~"^(amenity|shop|tourism|healthcare|office|public_transport|leisure|building|historic|craft|emergency|public_building)$"~"."'
    return f"""
[out:json][timeout:6];
(
  nwr["name"](around:{radius_m},{lat},{lng});
  nwr[{tagged_filter}](around:{radius_m},{lat},{lng});
  way["highway"](around:{radius_m},{lat},{lng});
);
out center tags 2000;
"""


def _neighborhood_quadrant_query(south: float, west: float, north: float, east: float) -> str:
    tagged_filter = r'~"^(amenity|shop|tourism|healthcare|office|public_transport|leisure|building|historic|craft|emergency|public_building)$"~"."'
    return f"""
[out:json][timeout:6];
(
  nwr["name"]({south},{west},{north},{east});
  nwr[{tagged_filter}]({south},{west},{north},{east});
  way["highway"]({south},{west},{north},{east});
);
out center tags 1000;
"""


def _neighborhood_names_query(lat: float, lng: float, radius_m: int) -> str:
    # Named features only (unnamed buildings would spend the result cap in dense blocks).
    return f"""
[out:json][timeout:8];
(
  nwr["name"][!"highway"](around:{radius_m},{lat},{lng});
  nwr["brand"][!"name"](around:{radius_m},{lat},{lng});
  node["entrance"](around:{min(radius_m, 600)},{lat},{lng});
);
out center tags 4000;
"""


def _neighborhood_roads_query(lat: float, lng: float, radius_m: int) -> str:
    # Road geometry lets "saamne / peeche / opposite" place the pin relative to the street.
    return f"""
[out:json][timeout:8];
way["highway"~"^(motorway|trunk|primary|secondary|tertiary|residential|service|unclassified|living_street|pedestrian)$"](around:{radius_m},{lat},{lng});
out geom tags 1500;
"""


async def fetch_area_index(
    lat: float,
    lng: float,
    names_radius_m: int = 1200,
    roads_radius_m: int = 700,
) -> list[dict]:
    """Fetch one neighbourhood's named features and road geometry in parallel (2 Overpass calls)."""
    (names, names_source, _), (roads, roads_source, _) = await asyncio.gather(
        _query_overpass_mirrors(
            _neighborhood_names_query(lat, lng, names_radius_m),
            radius=names_radius_m,
            filters={"named": True, "area_index": True},
        ),
        _query_overpass_mirrors(
            _neighborhood_roads_query(lat, lng, roads_radius_m),
            radius=roads_radius_m,
            filters={"roads": True, "geometry": True, "area_index": True},
        ),
    )
    if names_source != "live":
        return []
    return _dedupe_osm_elements(names + (roads if roads_source == "live" else []))


async def fetch_neighborhood(
    lat: float,
    lng: float,
    radius_m: int = 1500,
) -> list[dict]:
    """Fetch real OSM neighborhood features for a background local index."""
    query = _neighborhood_query(lat, lng, radius_m)
    elements, source, mirror = await _query_overpass_mirrors(
        query,
        radius=radius_m,
        filters={"named": True, "tagged_unnamed": True, "roads": True},
    )
    if source != "live" or len(elements) < 2000 or not mirror:
        return elements

    lat_delta = radius_m / 111_320.0
    cos_lat = max(0.1, abs(math.cos(math.radians(lat))))
    lng_delta = radius_m / (111_320.0 * cos_lat)
    south, north = lat - lat_delta, lat + lat_delta
    west, east = lng - lng_delta, lng + lng_delta
    mid_lat, mid_lng = (south + north) / 2.0, (west + east) / 2.0
    boxes = [
        (south, west, mid_lat, mid_lng),
        (south, mid_lng, mid_lat, east),
        (mid_lat, west, north, mid_lng),
        (mid_lat, mid_lng, north, east),
    ]
    queries = [
        _query_overpass_mirrors(
            _neighborhood_quadrant_query(*box),
            radius=radius_m,
            filters={"named": True, "tagged_unnamed": True, "roads": True, "quadrant": index + 1},
            mirror_urls=[mirror],
        )
        for index, box in enumerate(boxes)
    ]
    quadrants = await asyncio.gather(*queries, return_exceptions=True)
    split_elements = [
        element
        for outcome in quadrants
        if not isinstance(outcome, BaseException) and outcome[1] == "live"
        for element in outcome[0]
    ]
    if not split_elements:
        return elements
    return _dedupe_osm_elements(split_elements)


def _dedupe_osm_elements(elements: list[dict]) -> list[dict]:
    deduped: dict[tuple[Any, ...], dict] = {}
    for elem in elements:
        if elem.get("id") is not None:
            key = (elem.get("type"), elem.get("id"))
        else:
            latlng = _candidate_lat_lng(elem)
            tags = elem.get("tags", {})
            key = (elem.get("type"), latlng, tags.get("name"), tuple(sorted(tags.items())))
        deduped[key] = elem
    return list(deduped.values())


def _candidate_lat_lng(elem: dict) -> Optional[tuple[float, float]]:
    """Return a stable centre for OSM node, area, or geometry records."""
    if "center" in elem:
        return elem["center"]["lat"], elem["center"]["lon"]
    if "lat" in elem and "lon" in elem:
        return elem["lat"], elem["lon"]
    points = [
        (float(point["lat"]), float(point["lon"]))
        for point in (elem.get("geometry") or [])
        if "lat" in point and "lon" in point
    ]
    if points:
        return (
            sum(point[0] for point in points) / len(points),
            sum(point[1] for point in points) / len(points),
        )
    return None


async def geocode_area(
    area_hint: str,
    trace: Optional[list[dict[str, Any]]] = None,
    deadline: Optional[Deadline] = None,
) -> Optional[tuple[float, float]]:
    """
    Geocode a spoken area hint via Nominatim.
    Respects 1 req/sec rate limit, circuit breaker, and 7d cache.
    """
    q = area_hint.strip().lower()
    if not q:
        return None

    now = time.time()
    if q in _nominatim_cache:
        ts, coords = _nominatim_cache[q]
        if now - ts < _NOMINATIM_TTL:
            metrics.record_cache("nominatim", True)
            if trace is not None:
                trace.append({
                    "step": "query",
                    "ms": 0.0,
                    "detail": "Nominatim geocode cache",
                    "data": {
                        "service": "nominatim",
                        "radius_m": None,
                        "filters": {"q": area_hint, "country": "India"},
                        "count_returned": int(coords is not None),
                        "cap_hit": False,
                        "timeout": False,
                        "source": "cached",
                    },
                })
            return coords

    metrics.record_cache("nominatim", False)
    breaker = get_breaker("nominatim")
    if breaker.is_open():
        logger.warning("Nominatim circuit breaker open; skipping geocode")
        return None

    nominatim_base = settings.nominatim_url.rstrip("/")
    search_url = f"{nominatim_base}/search" if not nominatim_base.endswith("/search") else nominatim_base
    params = {"q": f"{area_hint}, India", "format": "json", "limit": 1}

    try:
        request_started = time.perf_counter()
        async with acquire_with_timeout(
            upstream_semaphore,
            timeout_s=deadline.timeout_for(3.0) if deadline else 3.0,
        ):
            resp = await osm_request("nominatim", "GET", search_url, params=params, timeout=4.0, deadline=deadline, trace=trace)
            items = resp.json()
            breaker.record_success()
            if items:
                coords = (float(items[0]["lat"]), float(items[0]["lon"]))
                _nominatim_cache[q] = (time.time(), coords)
                if trace is not None:
                    trace.append({
                        "step": "query",
                        "ms": round((time.perf_counter() - request_started) * 1000, 1),
                        "detail": "Nominatim geocode (1 result)",
                        "data": {
                            "service": "nominatim",
                            "radius_m": None,
                            "filters": {"q": area_hint, "country": "India"},
                            "count_returned": 1,
                            "cap_hit": False,
                            "timeout": False,
                            "source": "live",
                        },
                    })
                return coords
            if trace is not None:
                trace.append({
                    "step": "query",
                    "ms": round((time.perf_counter() - request_started) * 1000, 1),
                    "detail": "Nominatim geocode (0 results)",
                    "data": {
                        "service": "nominatim",
                        "radius_m": None,
                        "filters": {"q": area_hint, "country": "India"},
                        "count_returned": 0,
                        "cap_hit": False,
                        "timeout": False,
                        "source": "live",
                    },
                })
    except Exception as exc:
        breaker.record_failure()
        metrics.record_upstream_failure("nominatim")
        logger.warning("Nominatim geocode failed for %r: %s", area_hint, exception_message(exc))
        if trace is not None:
            trace.append({
                "step": "query",
                "ms": round((time.perf_counter() - request_started) * 1000, 1),
                "detail": f"Nominatim geocode failed: {type(exc).__name__}",
                "data": {
                    "service": "nominatim",
                    "radius_m": None,
                    "filters": {"q": area_hint, "country": "India"},
                    "count_returned": 0,
                    "cap_hit": False,
                    "timeout": isinstance(exc, (httpx.TimeoutException, TimeoutError)),
                    "error": type(exc).__name__,
                },
            })

    _nominatim_cache[q] = (time.time(), None)
    return None


async def fetch_candidates(
    lat: float,
    lng: float,
    radius: int = 1500,
    use_fixture: bool = False,
    trace: Optional[list[dict[str, Any]]] = None,
    deadline: Optional[Deadline] = None,
) -> tuple[list[dict], str]:
    """
    Returns (elements, source) where source is 'live', 'cached', or 'fixture'.
    """
    if use_fixture:
        elements = _load_fixture()
        if trace is not None:
            trace.append({
                "step": "query",
                "ms": 0.0,
                "detail": f"fixture candidates ({len(elements)})",
                "data": {
                    "service": "fixture",
                    "radius_m": radius,
                    "filters": ["explicit demo fixture"],
                    "count_returned": len(elements),
                    "cap_hit": False,
                    "timeout": False,
                    "source": "fixture",
                    "fixture_notice": True,
                },
            })
        return elements, "fixture"

    key = _cache_key(lat, lng, radius)
    now = time.time()
    if key in _cache:
        ts, data = _cache[key]
        if now - ts < _OVERPASS_TTL:
            metrics.record_cache("overpass", True)
            if trace is not None:
                trace.append({
                    "step": "query",
                    "ms": 0.0,
                    "detail": f"Overpass cache ({len(data)})",
                    "data": {
                        "service": "overpass",
                        "radius_m": radius,
                        "filters": ['nwr["name"]', 'way["highway"]'],
                        "count_returned": len(data),
                        "cap_hit": len(data) >= 400,
                        "timeout": False,
                        "source": "cached",
                    },
                })
            return data, "cached"

    metrics.record_cache("overpass", False)
    query = f"""
[out:json][timeout:6];
(
  nwr["name"](around:{radius},{lat},{lng});
  way["highway"](around:{radius},{lat},{lng});
);
out center geom tags 400;
"""
    filters = ['nwr["name"]', 'way["highway"]']
    elements, source, mirror = await _query_overpass_mirrors(
        query, radius=radius, filters=filters, trace=trace, deadline=deadline,
    )
    if source == "live":
        cap_hit = len(elements) >= 400
        if cap_hit:
            logger.info("Overpass result cap (400) reached at (%.4f, %.4f, r=%d); dense area may be truncated", lat, lng, radius)
        _cache[key] = (now, elements)
        return elements, source
    logger.warning("All healthy Overpass mirrors failed; no cached data is available")
    return [], source


async def fetch_landmark_candidates(
    lat: float,
    lng: float,
    radius: int,
    name_query: Optional[str],
    category_tags: list[dict[str, str]],
    use_fixture: bool = False,
    trace: Optional[list[dict[str, Any]]] = None,
    deadline: Optional[Deadline] = None,
) -> tuple[list[dict], str]:
    """Fetch one landmark's name/category matches plus nearby roads and entrances."""
    query, filters = _landmark_query(lat, lng, radius, name_query, category_tags)
    key = _landmark_cache_key(lat, lng, radius, name_query, category_tags)
    now = time.time()

    if use_fixture:
        elements = _load_fixture()
        _append_query_trace(
            trace,
            service="fixture",
            radius=radius,
            filters={**filters, "mode": "explicit demo"},
            count=len(elements),
            cap_hit=False,
            timeout=False,
            source="fixture",
            detail=f"explicit demo fixture ({len(elements)} elements)",
        )
        return elements, "fixture"

    cached = _cache.get(key)
    if cached:
        ts, data = cached
        if now - ts < _OVERPASS_TTL:
            metrics.record_cache("overpass", True)
            _append_query_trace(
                trace,
                service="overpass",
                radius=radius,
                filters=filters,
                count=len(data),
                cap_hit=False,
                timeout=False,
                source="cached",
                detail=f"Overpass landmark cache ({len(data)} elements)",
            )
            return data, "cached"

    metrics.record_cache("overpass", False)
    elements, source, mirror = await _query_overpass_mirrors(
        query, radius=radius, filters=filters, trace=trace, deadline=deadline,
    )
    if source == "live":
        _cache[key] = (time.time(), elements)
        return elements, source

    if cached:
        data = cached[1]
        _append_query_trace(
            trace,
            service="overpass",
            radius=radius,
            filters=filters,
            count=len(data),
            cap_hit=False,
            timeout=False,
            source="cached_stale",
            detail=f"Overpass failed; stale cache ({len(data)} elements)",
        )
        return data, "cached"

    return [], source


async def search_photon(
    query: str,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    radius_m: int = 3000,
    limit: int = 6,
    trace: Optional[list[dict[str, Any]]] = None,
    deadline: Optional[Deadline] = None,
) -> list[dict]:
    """
    Name-biased OSM search via Photon (photon.komoot.io).
    Returns Overpass-compatible node dicts filtered within radius_m when lat/lng provided.
    """
    q = query.strip()
    if not q:
        return []

    ck = f"{q.lower()}|{round(lat, 2) if lat is not None else 'x'}|{round(lng, 2) if lng is not None else 'x'}|{radius_m}"
    now = time.time()
    if ck in _photon_cache:
        ts, data = _photon_cache[ck]
        if now - ts < _OVERPASS_TTL:
            if trace is not None:
                trace.append({
                    "step": "query",
                    "ms": 0.0,
                    "detail": f"Photon cache ({len(data)})",
                    "data": {
                        "service": "photon",
                        "radius_m": radius_m,
                        "filters": {"q": q, "lat": lat, "lng": lng, "limit": limit},
                        "count_returned": len(data),
                        "cap_hit": len(data) >= limit,
                        "timeout": False,
                        "source": "cached",
                    },
                })
            return data

    params: dict[str, str | float | int] = {"q": q, "limit": limit}
    if lat is not None and lng is not None:
        params["lat"] = lat
        params["lon"] = lng

    request_started = time.perf_counter()
    try:
        async with acquire_with_timeout(
            upstream_semaphore,
            timeout_s=deadline.timeout_for(3.0) if deadline else 3.0,
        ):
            resp = await osm_request("photon", "GET", "https://photon.komoot.io/api/", params=params, timeout=4.0, deadline=deadline, trace=trace)
            features = resp.json().get("features", [])
    except Exception as exc:
        logger.warning("Photon search failed for %r: %s", q, exception_message(exc))
        if trace is not None:
            trace.append({
                "step": "query",
                "ms": round((time.perf_counter() - request_started) * 1000, 1),
                "detail": f"Photon search failed: {type(exc).__name__}",
                "data": {
                    "service": "photon",
                    "radius_m": radius_m,
                    "filters": {"q": q, "lat": lat, "lng": lng, "limit": limit},
                    "count_returned": 0,
                    "cap_hit": False,
                    "timeout": isinstance(exc, (httpx.TimeoutException, TimeoutError)),
                    "error": type(exc).__name__,
                },
            })
        return []

    from backend.app.geo import haversine

    out: list[dict] = []
    for f in features:
        props = f.get("properties", {})
        coords = f.get("geometry", {}).get("coordinates", [])
        name = props.get("name")
        if not name or len(coords) < 2:
            continue
        flon, flat = float(coords[0]), float(coords[1])
        if lat is not None and lng is not None:
            if haversine(lat, lng, flat, flon) > radius_m:
                continue
        tags: dict[str, str] = {"name": name}
        if props.get("osm_key") and props.get("osm_value"):
            tags[str(props["osm_key"])] = str(props["osm_value"])
        if props.get("street"):
            tags["addr:street"] = str(props["street"])
        for source_key, tag_key in (
            ("brand", "brand"),
            ("operator", "operator"),
            ("name", "name"),
            ("housenumber", "addr:housenumber"),
        ):
            if props.get(source_key):
                tags[tag_key] = str(props[source_key])
        out.append({"type": "node", "lat": flat, "lon": flon, "tags": tags})

    _photon_cache[ck] = (now, out)
    if trace is not None:
        trace.append({
            "step": "query",
            "ms": round((time.perf_counter() - request_started) * 1000, 1),
            "detail": f"Photon search ({len(out)})",
            "data": {
                "service": "photon",
                "radius_m": radius_m,
                "filters": {"q": q, "lat": lat, "lng": lng, "limit": limit},
                "count_returned": len(out),
                "cap_hit": len(out) >= limit,
                "timeout": False,
                "source": "live",
            },
        })
    return out


async def search_nominatim(
    query: str,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    radius_m: int = 3000,
    trace: Optional[list[dict[str, Any]]] = None,
    deadline: Optional[Deadline] = None,
) -> list[dict]:
    """Location-biased Nominatim fallback, cached and limited to one request/second."""
    q = query.strip()
    if not q:
        return []
    key = json.dumps([q.lower(), round(lat, 4) if lat is not None else None,
                      round(lng, 4) if lng is not None else None, radius_m])
    now = time.time()
    if key in _nominatim_search_cache:
        ts, data = _nominatim_search_cache[key]
        if now - ts < _OVERPASS_TTL:
            _append_query_trace(
                trace, service="nominatim", radius=radius_m,
                filters={"q": q, "lat": lat, "lng": lng, "bounded": True},
                count=len(data), cap_hit=False, timeout=False, source="cached",
                detail=f"Nominatim cache ({len(data)})",
            )
            return data

    params: dict[str, Any] = {"q": q, "format": "json", "limit": 50, "addressdetails": 1, "extratags": 1}
    if lat is not None and lng is not None:
        lat_delta = radius_m / 111_320.0
        cos_lat = max(0.1, abs(math.cos(math.radians(lat))))
        lng_delta = radius_m / (111_320.0 * cos_lat)
        west, east = lng - lng_delta, lng + lng_delta
        south, north = lat - lat_delta, lat + lat_delta
        params.update({"viewbox": f"{west},{north},{east},{south}", "bounded": 1})

    nominatim_base = settings.nominatim_url.rstrip("/")
    search_url = f"{nominatim_base}/search" if not nominatim_base.endswith("/search") else nominatim_base
    request_started = time.perf_counter()
    try:
        async with acquire_with_timeout(
            upstream_semaphore,
            timeout_s=deadline.timeout_for(3.0) if deadline else 3.0,
        ):
            response = await osm_request("nominatim", "GET", search_url, params=params, timeout=4.0, deadline=deadline, trace=trace)
            items = response.json()
    except Exception as exc:
        _append_query_trace(
            trace, service="nominatim", radius=radius_m,
            filters={"q": q, "lat": lat, "lng": lng, "bounded": lat is not None and lng is not None},
            count=0, cap_hit=False,
            timeout=isinstance(exc, (httpx.TimeoutException, TimeoutError)),
            detail=f"Nominatim search failed: {type(exc).__name__}",
            elapsed_ms=(time.perf_counter() - request_started) * 1000,
            extra={"error": type(exc).__name__},
        )
        return []

    from backend.app.geo import haversine

    elements: list[dict] = []
    for item in items:
        try:
            item_lat, item_lng = float(item["lat"]), float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if lat is not None and lng is not None and haversine(lat, lng, item_lat, item_lng) > radius_m:
            continue
        tags: dict[str, str] = {}
        name = item.get("name")
        if name:
            tags["name"] = str(name)
        extratags = item.get("extratags") or {}
        for key_name in ("brand", "operator", "alt_name", "short_name"):
            if extratags.get(key_name):
                tags[key_name] = str(extratags[key_name])
        address = item.get("address") or {}
        if address.get("road"):
            tags["addr:street"] = str(address["road"])
        item_class = item.get("class") or ""
        item_type = item.get("type") or ""
        if item_class and item_type:
            tags[str(item_class)] = str(item_type)
        elements.append({
            "type": "node",
            "lat": item_lat,
            "lon": item_lng,
            "tags": tags,
        })

    _nominatim_search_cache[key] = (time.time(), elements)
    _append_query_trace(
        trace, service="nominatim", radius=radius_m,
        filters={"q": q, "lat": lat, "lng": lng, "bounded": lat is not None and lng is not None},
        count=len(elements), cap_hit=len(items) >= 50, timeout=False, source="live",
        detail=f"Nominatim search ({len(elements)})",
        elapsed_ms=(time.perf_counter() - request_started) * 1000,
    )
    return elements
