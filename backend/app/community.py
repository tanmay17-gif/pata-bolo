"""
Pata Bolo – our own community landmark layer and private home pins.

Kept in a database separate from OpenStreetMap data (ODbL). Every coordinate here
comes from a customer's phone, a customer's dragged pin or a driver's arrival fix;
no OSM coordinate is ever copied in.

Privacy rules:
  * Callers are identified only by an HMAC of an unguessable device token.
  * Home pins are returned only to the caller who owns them.
  * A landmark is visible to other callers only once "trusted": a driver arrived
    there, or at least two different callers reported it.
  * Positions are "where people were when they referred to it".
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import math
import re
import time
import weakref
from pathlib import Path
from typing import Any, Optional

import aiosqlite

from backend.app.config import settings
from backend.app.digipin_util import encode_digipin, format_digipin
from backend.app.driver_links import _load_key
from backend.app.gazetteer import name_quality, phon, tokens
from backend.app.geo import haversine

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_ANON = "anon:"
_MERGE_RADIUS_M = 150.0
_MERGE_QUALITY = 0.8
# Words that describe the caller's own place; never published as a landmark.
_PERSONAL = {
    "home", "house", "ghar", "flat", "gate", "room", "door", "floor", "building", "my", "mera", "meri",
    "mere", "apna", "घर", "गेट", "फ्लैट", "வீடு", "கேட்",
}
_SOURCE_WEIGHT = {
    "driver_arrival": 2.0,
    "customer_drag": 1.0,
    "customer_gps": 1.0,
    "customer_compass": 1.0,
    "customer_relation": 0.8,
    "customer_voice": 0.8,
}


def caller_hash(token: Optional[str]) -> Optional[str]:
    if not token or not TOKEN_RE.match(token):
        return None
    return hmac.new(_load_key(), f"caller:{token}".encode(), hashlib.sha256).hexdigest()


def anonymous_hash(call_id: str) -> str:
    return _ANON + hashlib.sha256(call_id.encode()).hexdigest()[:24]


def _db_path() -> Path:
    return Path(settings.db_path).with_name("pata_landmarks.db")


_SCHEMA = """
        CREATE TABLE IF NOT EXISTS landmarks(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name_raw TEXT NOT NULL, name_norm TEXT NOT NULL,
            phon_key TEXT NOT NULL, category TEXT, lat REAL NOT NULL, lng REAL NOT NULL,
            sigma_m REAL NOT NULL, n_obs INTEGER NOT NULL, n_sources INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'candidate', created_at REAL NOT NULL, last_seen REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_landmarks_latlng ON landmarks(lat, lng);
        CREATE TABLE IF NOT EXISTS landmark_obs(
            id INTEGER PRIMARY KEY AUTOINCREMENT, landmark_id INTEGER NOT NULL, lat REAL NOT NULL,
            lng REAL NOT NULL, acc_m REAL NOT NULL, relation TEXT, source TEXT NOT NULL,
            caller_hash TEXT NOT NULL, ts REAL NOT NULL,
            UNIQUE(landmark_id, caller_hash, source));
        CREATE INDEX IF NOT EXISTS idx_obs_caller ON landmark_obs(caller_hash);
        CREATE TABLE IF NOT EXISTS home_pins(
            caller_hash TEXT PRIMARY KEY, lat REAL NOT NULL, lng REAL NOT NULL, digipin TEXT NOT NULL,
            directions_text TEXT NOT NULL DEFAULT '', lang TEXT NOT NULL DEFAULT 'hi',
            confirmations INTEGER NOT NULL DEFAULT 1, updated_at REAL NOT NULL);
        """


_setup_locks: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


async def _connect() -> aiosqlite.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = await aiosqlite.connect(str(path))
    try:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA busy_timeout=5000")
        # SQLite does not wait on a lock while switching to WAL, so set up one at a time.
        async with _setup_locks.setdefault(asyncio.get_running_loop(), asyncio.Lock()):
            await db.execute("PRAGMA journal_mode=WAL")
            await db.executescript(_SCHEMA)
    except BaseException:
        # A connection left open keeps its worker thread alive and blocks shutdown.
        await db.close()
        raise
    return db


def _box(lat: float, lng: float, radius_m: float) -> tuple[float, float, float, float]:
    d_lat = radius_m / 110_574.0
    d_lng = radius_m / max(1.0, 111_320.0 * abs(math.cos(math.radians(lat))))
    return lat - d_lat, lat + d_lat, lng - d_lng, lng + d_lng


def learnable(landmark: dict[str, Any]) -> bool:
    """Only distinctive spoken names ("ramu chai"), never the caller's own gate or house."""
    if not landmark.get("name_query"):
        return False
    words = set(str(landmark.get("name_query", "")).lower().split())
    return bool(words - _PERSONAL)


async def nearby(lat: float, lng: float, radius_m: float, caller: Optional[str]) -> list[dict[str, Any]]:
    """Landmarks this caller may see: trusted ones plus the caller's own candidates."""
    db = await _connect()
    try:
        cursor = await db.execute(
            "SELECT * FROM landmarks WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ? AND "
            "(status='trusted' OR id IN (SELECT landmark_id FROM landmark_obs WHERE caller_hash=?)) LIMIT 500",
            (*_box(lat, lng, radius_m), caller or ""),
        )
        rows = [dict(r) for r in await cursor.fetchall()]
    finally:
        await db.close()
    return [r for r in rows if haversine(lat, lng, r["lat"], r["lng"]) <= radius_m]


async def _recompute(db: aiosqlite.Connection, landmark_id: int) -> Optional[dict[str, Any]]:
    cursor = await db.execute("SELECT * FROM landmark_obs WHERE landmark_id=?", (landmark_id,))
    obs = [dict(r) for r in await cursor.fetchall()]
    if not obs:
        await db.execute("DELETE FROM landmarks WHERE id=?", (landmark_id,))
        return None

    def mean(items: list[dict]) -> tuple[float, float]:
        weights = [_SOURCE_WEIGHT.get(o["source"], 1.0) / max(o["acc_m"], 10.0) ** 2 for o in items]
        total = sum(weights)
        return (
            sum(o["lat"] * w for o, w in zip(items, weights)) / total,
            sum(o["lng"] * w for o, w in zip(items, weights)) / total,
        )

    # Median-based outlier cut: one wild report cannot drag the landmark away.
    inliers = obs
    if len(obs) >= 3:
        mid_lat = sorted(o["lat"] for o in obs)[len(obs) // 2]
        mid_lng = sorted(o["lng"] for o in obs)[len(obs) // 2]
        dists = sorted(haversine(mid_lat, mid_lng, o["lat"], o["lng"]) for o in obs)
        limit = max(75.0, 3 * dists[len(dists) // 2])
        inliers = [o for o in obs if haversine(mid_lat, mid_lng, o["lat"], o["lng"]) <= limit] or obs
    lat, lng = mean(inliers)
    sigma = max(15.0, math.sqrt(sum(haversine(lat, lng, o["lat"], o["lng"]) ** 2 for o in inliers) / len(inliers)))
    callers = {o["caller_hash"] for o in obs if not o["caller_hash"].startswith(_ANON)}
    arrived = any(o["source"] == "driver_arrival" for o in obs)
    status = "trusted" if arrived or len(callers) >= 2 else "candidate"
    n_sources = len({o["caller_hash"] for o in obs})
    await db.execute(
        "UPDATE landmarks SET lat=?, lng=?, sigma_m=?, n_obs=?, n_sources=?, status=?, last_seen=? WHERE id=?",
        (lat, lng, sigma, len(obs), n_sources, status, time.time(), landmark_id),
    )
    return {"id": landmark_id, "lat": lat, "lng": lng, "confirmations": len(obs), "status": status}


async def observe(
    landmarks: list[dict[str, Any]],
    lat: float,
    lng: float,
    acc_m: float,
    source: str,
    caller: str,
) -> list[dict[str, Any]]:
    """Record that these spoken landmarks refer to this position; return what changed."""
    usable = [lm for lm in landmarks if learnable(lm)]
    if not usable:
        return []
    learned: list[dict[str, Any]] = []
    db = await _connect()
    try:
        for lm in usable:
            name = str(lm.get("text") or lm.get("name_query")).strip()[:80]
            cursor = await db.execute(
                "SELECT * FROM landmarks WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?",
                _box(lat, lng, _MERGE_RADIUS_M),
            )
            quality, match = 0.0, None
            for row in await cursor.fetchall():
                score = name_quality(name, [row["name_raw"]])
                if score > quality and haversine(lat, lng, row["lat"], row["lng"]) <= _MERGE_RADIUS_M:
                    quality, match = score, dict(row)
            now = time.time()
            if match is not None and quality >= _MERGE_QUALITY:
                landmark_id, name = match["id"], match["name_raw"]
            else:
                key = " ".join(phon(t) for t in tokens(name))
                cursor = await db.execute(
                    "INSERT INTO landmarks(name_raw,name_norm,phon_key,category,lat,lng,sigma_m,n_obs,"
                    "n_sources,status,created_at,last_seen) VALUES(?,?,?,?,?,?,40,0,0,'candidate',?,?)",
                    (name, " ".join(tokens(name)), key, lm.get("category"), lat, lng, now, now),
                )
                landmark_id = cursor.lastrowid
            await db.execute(
                "INSERT OR REPLACE INTO landmark_obs(landmark_id,lat,lng,acc_m,relation,source,caller_hash,ts)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (landmark_id, lat, lng, max(5.0, acc_m), lm.get("relation"), source, caller, now),
            )
            result = await _recompute(db, landmark_id)
            if result:
                learned.append({"name": name, **result})
        await db.commit()
    finally:
        await db.close()
    return learned


async def retract(landmark_id: int, caller: str) -> bool:
    """Remove one caller's report of a landmark and refresh its aggregate.

    A correction must never erase another caller's report.  If this was the last
    report, ``_recompute`` removes the now-unobservable candidate landmark.
    """
    db = await _connect()
    try:
        cursor = await db.execute(
            "DELETE FROM landmark_obs WHERE landmark_id=? AND caller_hash=?",
            (landmark_id, caller),
        )
        changed = bool(cursor.rowcount)
        if changed:
            await _recompute(db, landmark_id)
        await db.commit()
        return changed
    finally:
        await db.close()


async def get_home(caller: Optional[str]) -> Optional[dict[str, Any]]:
    if not caller or caller.startswith(_ANON):
        return None
    db = await _connect()
    try:
        cursor = await db.execute("SELECT * FROM home_pins WHERE caller_hash=?", (caller,))
        row = await cursor.fetchone()
    finally:
        await db.close()
    return {k: row[k] for k in row.keys() if k != "caller_hash"} if row else None


async def save_home(
    caller: Optional[str], lat: float, lng: float, directions: str, lang: str, weight: float = 1.0,
) -> Optional[dict[str, Any]]:
    """Create or refine the caller's private door pin. A fix > 150 m away replaces it (they moved)."""
    if not caller or caller.startswith(_ANON):
        return None
    current = await get_home(caller)
    confirmations = 1
    if current and haversine(lat, lng, current["lat"], current["lng"]) <= _MERGE_RADIUS_M:
        n = min(int(current["confirmations"]), 5)
        lat = (current["lat"] * n + lat * weight) / (n + weight)
        lng = (current["lng"] * n + lng * weight) / (n + weight)
        confirmations = int(current["confirmations"]) + 1
        directions = directions or current["directions_text"]
    digipin = format_digipin(encode_digipin(lat, lng))
    db = await _connect()
    try:
        await db.execute(
            "INSERT OR REPLACE INTO home_pins VALUES(?,?,?,?,?,?,?,?)",
            (caller, lat, lng, digipin, directions[:300], lang, confirmations, time.time()),
        )
        await db.commit()
    finally:
        await db.close()
    return await get_home(caller)


async def forget(caller: str) -> dict[str, int]:
    """Delete a caller's home pin and every observation they contributed."""
    db = await _connect()
    try:
        cursor = await db.execute("SELECT DISTINCT landmark_id FROM landmark_obs WHERE caller_hash=?", (caller,))
        affected = [r[0] for r in await cursor.fetchall()]
        obs = (await db.execute("DELETE FROM landmark_obs WHERE caller_hash=?", (caller,))).rowcount
        homes = (await db.execute("DELETE FROM home_pins WHERE caller_hash=?", (caller,))).rowcount
        for landmark_id in affected:
            await _recompute(db, landmark_id)
        await db.commit()
    finally:
        await db.close()
    return {"home_pins": homes, "observations": obs}


async def trusted_geojson() -> dict[str, Any]:
    """Public export: trusted community landmarks only, never home pins."""
    db = await _connect()
    try:
        cursor = await db.execute("SELECT * FROM landmarks WHERE status='trusted' ORDER BY id LIMIT 5000")
        rows = await cursor.fetchall()
    finally:
        await db.close()
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [round(r["lng"], 5), round(r["lat"], 5)]},
                "properties": {
                    "name": r["name_raw"], "category": r["category"],
                    "confirmations": r["n_obs"], "uncertainty_m": round(r["sigma_m"]),
                },
            }
            for r in rows
        ],
    }
