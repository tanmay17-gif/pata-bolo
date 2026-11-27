"""Guide endpoint – route from driver to pin with landmark steps."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.guidance import get_guidance

router = APIRouter()


@router.get("/guide")
async def guide(
    from_: str,
    to: str,
    lang: str = "hi",
) -> dict:
    """
    from_: "lat,lng"  to: "lat,lng"
    """
    try:
        f_lat, f_lng = [float(x) for x in from_.split(",")]
        t_lat, t_lng = [float(x) for x in to.split(",")]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid coordinate format") from exc

    result = await get_guidance(
        from_lat=f_lat, from_lng=f_lng,
        to_lat=t_lat, to_lng=t_lng,
        lang=lang,
    )
    return result
