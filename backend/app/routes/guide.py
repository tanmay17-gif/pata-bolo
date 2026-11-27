"""Guide endpoint – route from driver to pin with landmark steps."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from backend.app.config import settings
from backend.app.guidance import get_guidance

router = APIRouter()


@router.get("/guide")
async def guide(
    from_: str = Query(..., alias="from"),
    to: str = Query(...),
    lang: str = "hi",
    phrase: Optional[str] = None,
) -> dict:
    """
    from: "lat,lng"  to: "lat,lng"
    """
    try:
        f_lat, f_lng = [float(x) for x in from_.split(",")]
        t_lat, t_lng = [float(x) for x in to.split(",")]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid coordinate format") from exc

    return await get_guidance(
        from_lat=f_lat,
        from_lng=f_lng,
        to_lat=t_lat,
        to_lng=t_lng,
        lang=lang,
        customer_phrase=phrase,
        use_fixture=settings.use_demo_fixture,
    )
