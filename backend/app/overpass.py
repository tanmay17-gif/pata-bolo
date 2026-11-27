"""
Pata Bolo – Overpass API client.
Fetches OSM candidates around a GPS fix.
Tries mirrors in order, caches by geohash + radius for 24 h.
Falls back to demo_overpass.json when all mirrors fail or DEMO_FIXTURE=1.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

_FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "demo_overpass.json"

# Simple in-process cache: key → (timestamp, data)
_cache: dict[str, tuple[float, list]] = {}
_CACHE_TTL = 86400  # 24 h


def _cache_key(lat: float, lng: float, radius: int) -> str:
    # Geohash-7 approximation using truncated coords
    key = f"{lat:.4f},{lng:.4f},{radius}"
    return hashlib.md5(key.encode()).hexdigest()


def _load_fixture() -> list[dict]:
    if _FIXTURE_PATH.exists():
        with _FIXTURE_PATH.open(encoding="utf-8") as f:
            data = json.load(f)
            return data.get("elements", [])
    return []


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
out center tags 400;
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

    # All mirrors failed — use fixture
    logger.warning("All Overpass mirrors failed; using fixture")
    elements = _load_fixture()
    return elements, "fixture"
