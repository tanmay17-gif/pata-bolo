"""Memory endpoint – list aliases, privacy-coarsened GeoJSON, and admin export/delete."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import JSONResponse

from backend.app.config import settings
from backend.app.memory import delete_alias, get_geojson, list_aliases

router = APIRouter()


def _require_admin(authorization: Optional[str]) -> None:
    token = settings.admin_token.strip()
    if not token:
        # Spec: if ADMIN_TOKEN is unset, admin endpoints return 404
        raise HTTPException(status_code=404, detail="Not found")
    expected = f"Bearer {token}"
    if authorization != expected and authorization != token:
        raise HTTPException(status_code=401, detail="Unauthorized")


@router.get("/memory")
async def memory() -> dict:
    aliases = await list_aliases()
    return {"aliases": aliases, "count": len(aliases)}


@router.get("/memory.geojson")
async def memory_geojson() -> JSONResponse:
    """Public GeoJSON: only aliases with >= 3 confirmations, coarsened to DIGIPIN level 9."""
    geojson = await get_geojson(min_confirmations=3, coarsen=True)
    return JSONResponse(content=geojson, media_type="application/geo+json")


@router.get("/memory/export")
async def memory_export(authorization: Optional[str] = Header(None)) -> JSONResponse:
    """Full uncoarsened export; requires ADMIN_TOKEN (404 if unset)."""
    _require_admin(authorization)
    geojson = await get_geojson(min_confirmations=1, coarsen=False)
    return JSONResponse(content=geojson, media_type="application/geo+json")


@router.delete("/memory/{alias_id}")
async def memory_delete(alias_id: int, authorization: Optional[str] = Header(None)) -> dict:
    """Delete an alias; requires ADMIN_TOKEN (404 if unset)."""
    _require_admin(authorization)
    deleted = await delete_alias(alias_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Alias not found")
    return {"ok": True, "deleted": alias_id}
