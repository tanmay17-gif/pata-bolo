"""Background OSM neighborhood prefetch and seven-day tile cache."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from pathlib import Path
from typing import Any

import aiosqlite

from backend.app.config import settings
from backend.app.geo import haversine
from backend.app.overpass import fetch_area_index

logger = logging.getLogger(__name__)

TILE_ZOOM = 15
TILE_TTL_SECONDS = 7 * 24 * 60 * 60
INDEX_NAMES_RADIUS_M = 1200
INDEX_ROADS_RADIUS_M = 700
# Tiles stored for one prefetch: only those well inside the names radius, so a
# lookup from a stored tile always has ~700 m+ of coverage around it.
PREFETCH_RADIUS_M = 500
MOVE_THRESHOLD_M = 300
_memory_tiles: dict[str, tuple[float, dict[str, Any]]] = {}
_call_prefetch: dict[str, tuple[float, float, float, asyncio.Task | None]] = {}
_inflight_tiles: dict[str, asyncio.Task] = {}


def tile_id(lat: float, lng: float, zoom: int = TILE_ZOOM) -> str:
    """Return a stable slippy-map tile id without embedding any place data."""
    lat = max(-85.05112878, min(85.05112878, lat))
    scale = 2**zoom
    x = int((lng + 180.0) / 360.0 * scale)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * scale)
    return f"{zoom}/{x}/{y}"


def _covering_tile_ids(lat: float, lng: float, radius_m: int) -> list[str]:
    lat_delta = radius_m / 110_574.0
    lng_delta = radius_m / max(1.0, 111_320.0 * abs(math.cos(math.radians(lat))))
    south, north = max(-85.0, lat - lat_delta), min(85.0, lat + lat_delta)
    west, east = max(-180.0, lng - lng_delta), min(180.0, lng + lng_delta)
    corners = [
        tile_id(south, west), tile_id(south, east),
        tile_id(north, west), tile_id(north, east),
    ]
    parsed = [tuple(map(int, item.split("/"))) for item in corners]
    zoom = TILE_ZOOM
    xs, ys = [item[1] for item in parsed], [item[2] for item in parsed]
    return [f"{zoom}/{x}/{y}" for x in range(min(xs), max(xs) + 1) for y in range(min(ys), max(ys) + 1)]


async def _db_connect() -> aiosqlite.Connection:
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    db = await aiosqlite.connect(settings.db_path)
    await db.execute("PRAGMA busy_timeout=5000")
    await db.execute(
        """CREATE TABLE IF NOT EXISTS osm_tiles (
            tile_id TEXT PRIMARY KEY,
            fetched_at REAL NOT NULL,
            payload TEXT NOT NULL
        )"""
    )
    return db


async def _store(lat: float, lng: float, elements: list[dict]) -> None:
    if not elements:
        return
    fetched_at = time.time()
    entry = {
        "center": {"lat": lat, "lng": lng},
        "elements": elements,
    }
    payload = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
    keys = _covering_tile_ids(lat, lng, PREFETCH_RADIUS_M)
    for key in keys:
        _memory_tiles[key] = (fetched_at, entry)
    db = await _db_connect()
    try:
        await db.executemany(
            "INSERT OR REPLACE INTO osm_tiles(tile_id, fetched_at, payload) VALUES (?, ?, ?)",
            [(key, fetched_at, payload) for key in keys],
        )
        await db.execute("DELETE FROM osm_tiles WHERE fetched_at < ?", (fetched_at - TILE_TTL_SECONDS,))
        await db.commit()
    finally:
        await db.close()


def _inflight_for(lat: float, lng: float) -> asyncio.Task | None:
    key = tile_id(lat, lng)
    task = _inflight_tiles.get(key)
    if task is not None and task.done():
        _inflight_tiles.pop(key, None)
        return None
    return task


async def get_local_index(lat: float, lng: float, wait_s: float = 0.0) -> dict[str, Any] | None:
    """Read a non-expired neighborhood for a GPS tile; optionally wait for an in-flight prefetch."""
    found = await _read_local_index(lat, lng)
    if found is not None or wait_s <= 0:
        return found
    task = _inflight_for(lat, lng)
    if task is None:
        return None
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=wait_s)
    except (asyncio.TimeoutError, Exception):
        return None
    return await _read_local_index(lat, lng)


async def _read_local_index(lat: float, lng: float) -> dict[str, Any] | None:
    key = tile_id(lat, lng)
    now = time.time()
    cached = _memory_tiles.get(key)
    if cached:
        fetched_at, entry = cached
        if now - fetched_at < TILE_TTL_SECONDS:
            return {**entry, "source": "index", "age_s": now - fetched_at}
        _memory_tiles.pop(key, None)

    try:
        db = await _db_connect()
        try:
            cursor = await db.execute(
                "SELECT fetched_at, payload FROM osm_tiles WHERE tile_id=?", (key,)
            )
            row = await cursor.fetchone()
        finally:
            await db.close()
        if row and now - float(row[0]) < TILE_TTL_SECONDS:
            entry = json.loads(row[1])
            _memory_tiles[key] = (float(row[0]), entry)
            return {**entry, "source": "cache", "age_s": now - float(row[0])}
    except Exception as exc:
        logger.warning("Neighborhood tile cache read failed (%s)", type(exc).__name__)
    return None


async def _prefetch(lat: float, lng: float) -> None:
    try:
        elements = await fetch_area_index(lat, lng, INDEX_NAMES_RADIUS_M, INDEX_ROADS_RADIUS_M)
        await _store(lat, lng, elements)
        if elements:
            logger.info("Neighborhood prefetch complete: %d map features", len(elements))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("Neighborhood prefetch failed (%s)", type(exc).__name__)


def schedule_prefetch(call_id: str, lat: float, lng: float) -> bool:
    """Schedule a tolerant background fetch for a new or moved customer fix."""
    if settings.use_demo_fixture:
        return False
    now = time.time()
    previous = _call_prefetch.get(call_id)
    if previous and now - previous[2] > 1800:
        _call_prefetch.pop(call_id, None)
        previous = None
    if previous and haversine(previous[0], previous[1], lat, lng) <= MOVE_THRESHOLD_M:
        return False
    if previous and previous[3] and not previous[3].done():
        previous[3].cancel()
    inflight = _inflight_for(lat, lng)
    if inflight is not None:
        task = inflight
    else:
        task = asyncio.create_task(_prefetch(lat, lng), name=f"osm-prefetch-{call_id}")
        for key in _covering_tile_ids(lat, lng, 300):
            _inflight_tiles[key] = task
    _call_prefetch[call_id] = (lat, lng, now, task)
    if len(_call_prefetch) > 1024:
        oldest = min(_call_prefetch, key=lambda key: _call_prefetch[key][2])
        _call_prefetch.pop(oldest, None)
    return True
