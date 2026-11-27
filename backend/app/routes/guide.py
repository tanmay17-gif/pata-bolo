"""Guide endpoint – route from driver to pin with landmark steps + signed driver links."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request

from backend.app.config import settings
from backend.app.driver_links import make_driver_url, verify_driver_url
from backend.app.guidance import get_guidance

router = APIRouter()


@router.get("/guide")
async def guide(
    from_: str = Query(..., alias="from"),
    to: str = Query(...),
    lang: Literal["hi", "en", "mr", "ta"] = "hi",
    phrase: Optional[str] = Query(None, max_length=500),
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


@router.get("/sign-link")
async def sign_driver_link(
    request: Request,
    digipin: str = Query(..., min_length=8, max_length=16),
    l: Literal["hi", "en", "mr", "ta"] = "hi",
    t: str = Query("", max_length=500),
) -> dict:
    """Return a signed HMAC-SHA256 expiring driver URL."""
    base = str(request.base_url).rstrip("/")
    url = make_driver_url(base, digipin, l, t)
    # Extract path + query for relative usage
    path_and_query = url[len(base):]
    return {"url": url, "path": path_and_query}


@router.get("/verify-link")
async def verify_link(
    digipin: str = Query(...),
    l: str = Query("hi"),
    exp: Optional[str] = Query(None),
    sig: Optional[str] = Query(None),
) -> dict:
    """
    Verify an expiring signed driver link.
    Links without exp/sig remain valid for backwards compatibility in tests/local dev
    unless signed parameters are supplied and invalid/expired.
    """
    if not exp and not sig:
        return {"valid": True, "signed": False}
    if not exp or not sig:
        return {"valid": False, "signed": True, "reason": "invalid"}
    ok = verify_driver_url(digipin, l, exp, sig)
    return {"valid": ok, "signed": True, "reason": None if ok else "expired_or_invalid"}
