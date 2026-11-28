"""
Pata Bolo – SQLite memory for landmark aliases.
Schema: aliases(id, alias_norm, alias_raw, lang, digipin, lat, lng, confirmations, first_seen, last_seen)
Stores no audio and no user ID; snaps coordinates to the DIGIPIN cell center.

Hardening (Stage 3):
- PRAGMA journal_mode=WAL
- PRAGMA busy_timeout=5000
- PRAGMA user_version=1
- Daily backup to /app/data/backups (keep 7)
- Public GeoJSON export coarsened to DIGIPIN level 9 and requires >= 3 confirmations
"""
from __future__ import annotations

import asyncio
import logging
import math
import shutil
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

from backend.app.config import settings
from backend.app.digipin_util import decode_digipin, format_digipin

logger = logging.getLogger(__name__)


async def _get_db() -> aiosqlite.Connection:
    db_path = Path(settings.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = await aiosqlite.connect(str(db_path))
    try:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA busy_timeout=5000")
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA user_version=1")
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
        await db.execute("CREATE INDEX IF NOT EXISTS idx_alias_latlng ON aliases(lat, lng)")
        await db.commit()
    except BaseException:
        # A connection left open keeps its worker thread alive and blocks shutdown.
        await db.close()
        raise
    return db


def _normalise_alias(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower().strip()


def _snap_to_digipin_cell(digipin: str, lat: float, lng: float) -> tuple[float, float]:
    """Snap coordinates to the DIGIPIN cell center for privacy and consistency."""
    try:
        if digipin and digipin != "N/A":
            return decode_digipin(digipin)
    except Exception:
        pass
    return lat, lng


def _coarsen_to_level9(digipin: str, lat: float, lng: float) -> tuple[str, float, float]:
    """
    Coarsen a 10-char DIGIPIN to level 9 (~15 m cell) by fixing last char to '5' (center)
    or dropping precision so exact 4 m locations are not leaked in public GeoJSON.
    """
    clean = digipin.replace("-", "").replace(" ", "").upper()
    if len(clean) == 10:
        coarsened_raw = clean[:9] + "5"
        try:
            clat, clng = decode_digipin(coarsened_raw)
            return format_digipin(coarsened_raw), round(clat, 4), round(clng, 4)
        except Exception:
            pass
    return digipin, round(lat, 4), round(lng, 4)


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
    snapped_lat, snapped_lng = _snap_to_digipin_cell(digipin, lat, lng)
    db = await _get_db()
    try:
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
                (alias_norm, alias_raw, lang, digipin, snapped_lat, snapped_lng),
            )
        await db.commit()
    finally:
        await db.close()


async def get_aliases_near(lat: float, lng: float, radius_m: float = 2000.0) -> list[dict]:
    """Return aliases near a GPS point, with a score boost based on confirmations."""
    from backend.app.geo import haversine
    db = await _get_db()
    try:
        # Bounding box first (indexed), exact distance after: nearby aliases are
        # never crowded out by popular aliases from other cities.
        lat_delta = radius_m / 110_574.0
        lng_delta = radius_m / max(1.0, 111_320.0 * abs(math.cos(math.radians(lat))))
        cursor = await db.execute(
            "SELECT * FROM aliases WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ? "
            "ORDER BY confirmations DESC LIMIT 500",
            (lat - lat_delta, lat + lat_delta, lng - lng_delta, lng + lng_delta),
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
            "SELECT * FROM aliases ORDER BY last_seen DESC, id DESC LIMIT 200"
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]
    finally:
        await db.close()


async def delete_alias(alias_id: int) -> bool:
    db = await _get_db()
    try:
        cur = await db.execute("DELETE FROM aliases WHERE id=?", (alias_id,))
        await db.commit()
        return cur.rowcount > 0
    finally:
        await db.close()


async def get_geojson(min_confirmations: int = 3, coarsen: bool = True) -> dict:
    """
    Public GeoJSON export: returns only aliases with >= min_confirmations,
    coarsened to DIGIPIN level 9 by default.
    """
    aliases = await list_aliases()
    features = []
    for a in aliases:
        if a["confirmations"] < min_confirmations:
            continue
        dp = a["digipin"]
        lat, lng = a["lat"], a["lng"]
        if coarsen:
            dp, lat, lng = _coarsen_to_level9(dp, lat, lng)
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [lng, lat]},
            "properties": {
                "alias_raw": a["alias_raw"],
                "lang": a["lang"],
                "digipin": dp,
                "confirmations": a["confirmations"],
                "last_seen": a["last_seen"],
            },
        })
    return {
        "type": "FeatureCollection",
        "features": features,
    }


def backup_database() -> None:
    """Copy SQLite DB to backups dir, keeping the 7 most recent backups."""
    db_path = Path(settings.db_path)
    if not db_path.exists():
        return
    backups_dir = db_path.parent / "backups"
    try:
        backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        dest = backups_dir / f"patabolo-{stamp}.db"
        if not dest.exists():
            shutil.copy2(db_path, dest)
            logger.info("SQLite backup written: %s", dest)

        # Keep latest 7
        existing = sorted(backups_dir.glob("patabolo-*.db"))
        for old in existing[:-7]:
            old.unlink(missing_ok=True)
    except Exception as exc:
        logger.warning("SQLite backup failed: %s", exc)


async def daily_backup_loop() -> None:
    """Background loop that creates a daily SQLite backup."""
    while True:
        backup_database()
        await asyncio.sleep(86400)
