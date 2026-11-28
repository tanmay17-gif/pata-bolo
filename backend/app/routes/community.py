"""Community landmark layer: public export of trusted landmarks, and caller data deletion."""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import JSONResponse

from backend.app import community

router = APIRouter()


@router.get("/landmarks.geojson")
async def landmarks_geojson() -> JSONResponse:
    """Trusted community landmarks only. Home pins are never exported."""
    return JSONResponse(content=await community.trusted_geojson(), media_type="application/geo+json")


@router.delete("/me")
async def delete_me(x_caller_token: str = Header(..., min_length=16, max_length=128)) -> dict:
    """Delete this caller's saved door and every landmark report they contributed."""
    caller = community.caller_hash(x_caller_token)
    if not caller:
        raise HTTPException(status_code=400, detail="Invalid caller token")
    return {"ok": True, "deleted": await community.forget(caller)}
