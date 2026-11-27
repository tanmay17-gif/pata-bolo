"""
Pata Bolo – SQLite memory for landmark aliases.
Schema: aliases(id, alias_norm, alias_raw, lang, digipin, lat, lng, confirmations, first_seen, last_seen)
"""
from __future__ import annotations

import logging
import os
import unicodedata
from pathlib import Path

import aiosqlite

from backend.app.config import settings

logger = logging.getLogger(__name__)

_DB_PATH = settings.db_path


async def _get_db() -> aiosqlite.Connection:
    db_dir = Path(_DB_PATH).parent
    db_dir.mkdir(parents=True, exist_ok=True)
    db = await aiosqlite.connect(_DB_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("""
        CREATE TABLE IF NOT EXISTS aliases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alias_norm TEXT NOT NULL,
            alias_raw TEXT NOT NULL,
            lang TEXT NOT NULL DEFAULT 'hi',
            digipin TEXT NOT NULL,
            lat REAL NOT NULL,
            lng REAL NOT NULL,
            confirmations INTEGER NOT NULL DEFAULT 1,
            first_seen TEXT NOT NULL DEFAULT (datetime('now')),
            last_seen TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    await db.execute("CREATE INDEX IF NOT EXISTS idx_alias_norm ON aliases(alias_norm)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_digipin ON aliases(digipin)")
    await db.commit()
    return db


def _normalise_alias(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower().strip()


async def upsert_alias(
    alias_raw: str,
    lang: str,
    digipin: str,
    lat: float,
    lng: float,
) -> None:
    alias_norm = _normalise_alias(alias_raw)
    if not alias_norm:
        return
    db = await _get_db()
    try:
        async with db:
            existing = await db.execute(
                "SELECT id, confirmations FROM aliases WHERE alias_norm=? AND digipin=?",
                (alias_norm, digipin),
            )
            row = await existing.fetchone()
            if row:
                await db.execute(
                    "UPDATE aliases SET confirmations=confirmations+1, last_seen=datetime('now') WHERE id=?",
                    (row["id"],),
                )
            else:
                await db.execute(
                    """INSERT INTO aliases (alias_norm, alias_raw, lang, digipin, lat, lng, confirmations)
                       VALUES (?, ?, ?, ?, ?, ?, 1)""",
                    (alias_norm, alias_raw, lang, digipin, lat, lng),
                )
    finally:
        await db.close()


async def get_aliases_near(lat: float, lng: float, radius_m: float = 2000.0) -> list[dict]:
    """Return aliases near a GPS point, with a score boost based on confirmations."""
    from backend.app.geo import haversine
    db = await _get_db()
    try:
        cursor = await db.execute(
            "SELECT * FROM aliases ORDER BY confirmations DESC LIMIT 500"
        )
        rows = await cursor.fetchall()
        result = []
        for row in rows:
            dist = haversine(lat, lng, row["lat"], row["lng"])
            if dist <= radius_m:
                score = min(1.0, 0.6 + 0.1 * row["confirmations"])
                result.append({
                    **dict(row),
                    "distance_m": dist,
                    "score": score,
                })
        return result
    finally:
        await db.close()


async def list_aliases() -> list[dict]:
    db = await _get_db()
    try:
        cursor = await db.execute(
            "SELECT * FROM aliases ORDER BY last_seen DESC LIMIT 200"
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]
    finally:
        await db.close()


async def get_geojson() -> dict:
    aliases = await list_aliases()
    features = []
    for a in aliases:
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [a["lng"], a["lat"]]},
            "properties": {
                "alias_raw": a["alias_raw"],
                "lang": a["lang"],
                "digipin": a["digipin"],
                "confirmations": a["confirmations"],
                "last_seen": a["last_seen"],
            },
        })
    return {
        "type": "FeatureCollection",
        "features": features,
    }
