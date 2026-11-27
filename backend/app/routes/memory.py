"""Memory endpoint – list aliases and GeoJSON export."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from backend.app.memory import list_aliases, get_geojson

router = APIRouter()


@router.get("/memory")
async def memory() -> dict:
    aliases = await list_aliases()
    return {"aliases": aliases, "count": len(aliases)}


@router.get("/memory.geojson")
async def memory_geojson() -> JSONResponse:
    geojson = await get_geojson()
    return JSONResponse(content=geojson, media_type="application/geo+json")
