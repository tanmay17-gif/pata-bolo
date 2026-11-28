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
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from backend.app.circuit_breaker import get_breaker
from backend.app.concurrency import acquire_with_timeout, upstream_semaphore
from backend.app.config import settings
from backend.app.metrics import metrics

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
_OVERPASS_TTL = 86400        # 24 h
_NOMINATIM_TTL = 7 * 86400   # 7 d
_last_nominatim_ts = 0.0


def _overpass_mirrors() -> list[str]:
    if settings.overpass_urls:
        mirrors = [u.strip() for u in settings.overpass_urls.split(",") if u.strip()]
        if mirrors:
            return mirrors
    return _DEFAULT_MIRRORS


def _user_agent() -> str:
    email = settings.contact_email or settings.nominatim_email or "patabolo@example.com"
    return f"PataBolo/2.0 ({email})"


def _cache_key(lat: float, lng: float, radius: int) -> str:
    key = f"{lat:.3f},{lng:.3f},{radius}"
    return hashlib.md5(key.encode()).hexdigest()


def _load_fixture() -> list[dict]:
    if _FIXTURE_PATH.exists():
        with _FIXTURE_PATH.open(encoding="utf-8") as f:
            data = json.load(f)
            return data.get("elements", [])
    return []


async def geocode_area(
    area_hint: str,
    trace: Optional[list[dict[str, Any]]] = None,
) -> Optional[tuple[float, float]]:
    """
    Geocode an area_hint string (e.g. 'Andheri') via Nominatim.
    Respects 1 req/sec rate limit, circuit breaker, and 7d cache.
    """
    global _last_nominatim_ts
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

    wait = 1.0 - (now - _last_nominatim_ts)
    if wait > 0:
        await asyncio.sleep(wait)

    nominatim_base = settings.nominatim_url.rstrip("/")
    search_url = f"{nominatim_base}/search" if not nominatim_base.endswith("/search") else nominatim_base
    headers = {"User-Agent": _user_agent()}
    params = {"q": f"{area_hint}, India", "format": "json", "limit": 1}

    try:
        request_started = time.perf_counter()
        async with acquire_with_timeout(upstream_semaphore, timeout_s=3.0):
            _last_nominatim_ts = time.time()
            async with httpx.AsyncClient(timeout=8.0, headers=headers) as client:
                resp = await client.get(search_url, params=params)
                resp.raise_for_status()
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
        logger.warning("Nominatim geocode failed for %r: %s", area_hint, exc)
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
                    "fixture_notice": False,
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
    breaker = get_breaker("overpass")
    if breaker.is_open():
        logger.warning("Overpass circuit breaker open; using fixture")
        elements = _load_fixture()
        if trace is not None:
            trace.append({
                "step": "query",
                "ms": 0.0,
                "detail": "Overpass circuit open; fixture fallback",
                "data": {
                    "service": "overpass",
                    "radius_m": radius,
                    "filters": ['nwr["name"]', 'way["highway"]'],
                    "count_returned": len(elements),
                    "cap_hit": False,
                    "timeout": False,
                    "source": "fixture",
                    "fixture_notice": True,
                    "circuit_open": True,
                },
            })
        return elements, "fixture"

    query = f"""
[out:json][timeout:10];
(
  nwr["name"](around:{radius},{lat},{lng});
  way["highway"](around:{radius},{lat},{lng});
);
out center geom tags 400;
"""
    headers = {"User-Agent": _user_agent(), "Accept": "application/json, */*"}

    for mirror in _overpass_mirrors():
        request_started = time.perf_counter()
        try:
            async with acquire_with_timeout(upstream_semaphore, timeout_s=3.0):
                async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
                    resp = await client.post(mirror, data={"data": query})
                    resp.raise_for_status()
                    elements = resp.json().get("elements", [])
                    cap_hit = len(elements) >= 400
                    if len(elements) >= 400:
                        logger.info("Overpass result cap (400) reached at (%.4f, %.4f, r=%d); dense area may be truncated", lat, lng, radius)
                    _cache[key] = (now, elements)
                    breaker.record_success()
                    if trace is not None:
                        trace.append({
                            "step": "query",
                            "ms": round((time.perf_counter() - request_started) * 1000, 1),
                            "detail": f"Overpass {mirror} ({len(elements)} results)",
                            "data": {
                                "service": "overpass",
                                "mirror": mirror,
                                "radius_m": radius,
                                "filters": ['nwr["name"]', 'way["highway"]'],
                                "count_returned": len(elements),
                                "cap_hit": cap_hit,
                                "timeout": False,
                                "source": "live",
                            },
                        })
                    return elements, "live"
        except Exception as exc:
            metrics.record_upstream_failure("overpass")
            logger.warning("Overpass mirror %s failed: %s", mirror, exc)
            if trace is not None:
                trace.append({
                    "step": "query",
                    "ms": round((time.perf_counter() - request_started) * 1000, 1),
                    "detail": f"Overpass {mirror} failed: {type(exc).__name__}",
                    "data": {
                        "service": "overpass",
                        "mirror": mirror,
                        "radius_m": radius,
                        "filters": ['nwr["name"]', 'way["highway"]'],
                        "count_returned": 0,
                        "cap_hit": False,
                        "timeout": isinstance(exc, (httpx.TimeoutException, TimeoutError)),
                        "error": type(exc).__name__,
                    },
                })

    breaker.record_failure()
    logger.warning("All Overpass mirrors failed; using fixture")
    elements = _load_fixture()
    if trace is not None:
        trace.append({
            "step": "query",
            "ms": 0.0,
            "detail": f"fixture fallback after Overpass failures ({len(elements)})",
            "data": {
                "service": "fixture",
                "radius_m": radius,
                "filters": ['nwr["name"]', 'way["highway"]'],
                "count_returned": len(elements),
                "cap_hit": False,
                "timeout": False,
                "source": "fixture",
                "fixture_notice": True,
                "reason": "all Overpass mirrors failed",
            },
        })
    return elements, "fixture"


async def search_photon(
    query: str,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    radius_m: int = 3000,
    limit: int = 6,
    trace: Optional[list[dict[str, Any]]] = None,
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

    headers = {"User-Agent": _user_agent(), "Accept": "application/json"}
    request_started = time.perf_counter()
    try:
        async with acquire_with_timeout(upstream_semaphore, timeout_s=3.0):
            async with httpx.AsyncClient(timeout=5.0, headers=headers) as client:
                resp = await client.get("https://photon.komoot.io/api/", params=params)
                resp.raise_for_status()
                features = resp.json().get("features", [])
    except Exception as exc:
        logger.warning("Photon search failed for %r: %s", q, exc)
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
