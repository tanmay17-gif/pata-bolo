"""
Pata Bolo – Overpass API & Nominatim client.
Fetches OSM candidates around a GPS fix.
Tries mirrors in order, caches by geohash-7 + radius for 24 h.
Falls back to demo_overpass.json when all mirrors fail or DEMO_FIXTURE=1.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Optional

import httpx

from backend.app.config import settings

logger = logging.getLogger(__name__)

_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
_FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "demo_overpass.json"

# In-process caches: key → (timestamp, data)
_cache: dict[str, tuple[float, list]] = {}
_nominatim_cache: dict[str, tuple[float, Optional[tuple[float, float]]]] = {}
_CACHE_TTL = 86400  # 24 h
_last_nominatim_ts = 0.0


def _cache_key(lat: float, lng: float, radius: int) -> str:
    # Geohash-7 precision (~150m grid)
    key = f"{lat:.3f},{lng:.3f},{radius}"
    return hashlib.md5(key.encode()).hexdigest()


def _load_fixture() -> list[dict]:
    if _FIXTURE_PATH.exists():
        with _FIXTURE_PATH.open(encoding="utf-8") as f:
            data = json.load(f)
            return data.get("elements", [])
    return []


async def geocode_area(area_hint: str) -> Optional[tuple[float, float]]:
    """
    Geocode an area_hint string (e.g. 'Andheri') via Nominatim.
    Respects 1 req/sec rate limit and sends a User-Agent.
    """
    global _last_nominatim_ts
    q = area_hint.strip().lower()
    if not q:
        return None

    now = time.time()
    if q in _nominatim_cache:
        ts, coords = _nominatim_cache[q]
        if now - ts < _CACHE_TTL:
            return coords

    wait = 1.0 - (now - _last_nominatim_ts)
    if wait > 0:
        await asyncio.sleep(wait)

    headers = {
        "User-Agent": f"PataBolo/0.1 ({settings.nominatim_email})",
    }
    params = {
        "q": f"{area_hint}, India",
        "format": "json",
        "limit": 1,
    }
    try:
        _last_nominatim_ts = time.time()
        async with httpx.AsyncClient(timeout=8.0, headers=headers) as client:
            resp = await client.get(_NOMINATIM_URL, params=params)
            resp.raise_for_status()
            items = resp.json()
            if items:
                coords = (float(items[0]["lat"]), float(items[0]["lon"]))
                _nominatim_cache[q] = (time.time(), coords)
                return coords
    except Exception as exc:
        logger.warning("Nominatim geocode failed for %r: %s", area_hint, exc)

    _nominatim_cache[q] = (time.time(), None)
    return None


async def fetch_candidates(
    lat: float,
    lng: float,
    radius: int = 1500,
    use_fixture: bool = False,
) -> tuple[list[dict], str]:
    """
    Returns (elements, source) where source is 'live', 'cached', or 'fixture'.
    """
    if use_fixture:
        return _load_fixture(), "fixture"

    key = _cache_key(lat, lng, radius)
    now = time.time()
    if key in _cache:
        ts, data = _cache[key]
        if now - ts < _CACHE_TTL:
            return data, "cached"

    query = f"""
[out:json][timeout:10];
(
  nwr["name"](around:{radius},{lat},{lng});
  way["highway"](around:{radius},{lat},{lng});
);
out center geom tags 400;
"""

    for mirror in _MIRRORS:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(mirror, data={"data": query})
                resp.raise_for_status()
                elements = resp.json().get("elements", [])
                _cache[key] = (now, elements)
                return elements, "live"
        except Exception as exc:
            logger.warning("Overpass mirror %s failed: %s", mirror, exc)

    logger.warning("All Overpass mirrors failed; using fixture")
    elements = _load_fixture()
    return elements, "fixture"
