"""Shared HTTP policy for Overpass, Nominatim, and Photon requests."""
from __future__ import annotations

import asyncio
import logging
import time
import weakref
from typing import Any, Optional

import httpx

from backend.app.config import settings
from backend.app.deadline import Deadline

logger = logging.getLogger(__name__)
_RATE_LIMITED_SERVICES = {"nominatim", "photon"}
_MIN_INTERVAL_SECONDS = 1.0
_loop_states: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def user_agent() -> str:
    """Return an honest, identifiable agent using only configured project details."""
    public_or_repo = settings.public_url.strip() or settings.repo_url.strip()
    contact = settings.contact_email.strip() or settings.nominatim_email.strip()
    details = []
    if public_or_repo:
        details.append(public_or_repo)
    if contact:
        details.append(f"contact: {contact}")
    suffix = f" ({'; '.join(details)})" if details else ""
    return f"PataBolo/1.0{suffix}"


def _headers() -> dict[str, str]:
    headers = {"User-Agent": user_agent(), "Accept": "*/*"}
    if settings.public_url.strip():
        headers["Referer"] = settings.public_url.strip()
    return headers


def exception_message(exc: BaseException) -> str:
    """Avoid blank exception text in logs and trace details."""
    return str(exc).strip() or type(exc).__name__


async def _throttle(service: str, deadline: Optional[Deadline] = None) -> None:
    if service not in _RATE_LIMITED_SERVICES:
        return

    loop = asyncio.get_running_loop()
    state = _loop_states.get(loop)
    if state is None:
        state = {"locks": {}, "last_request": {}}
        _loop_states[loop] = state
    lock = state["locks"].setdefault(service, asyncio.Lock())
    async with lock:
        elapsed = time.monotonic() - state["last_request"].get(service, 0.0)
        wait = _MIN_INTERVAL_SECONDS - elapsed
        if wait > 0:
            if deadline is not None:
                wait = min(wait, deadline.timeout_for(wait))
            await asyncio.sleep(wait)
            if deadline is not None and deadline.expired:
                raise asyncio.TimeoutError("utterance deadline expired during service throttle")
        state["last_request"][service] = time.monotonic()


async def request(
    service: str,
    method: str,
    url: str,
    *,
    params: Optional[dict[str, Any]] = None,
    data: Any = None,
    timeout: float = 4.0,
    deadline: Optional[Deadline] = None,
) -> httpx.Response:
    """Issue one OSM-family request with shared headers and service policy."""
    await _throttle(service, deadline)
    effective_timeout = min(timeout, 4.0)
    if deadline is not None:
        effective_timeout = deadline.timeout_for(effective_timeout)
    request_params = dict(params or {})
    if service == "nominatim":
        email = settings.nominatim_email.strip() or settings.contact_email.strip()
        if email:
            request_params.setdefault("email", email)

    async with httpx.AsyncClient(
        timeout=effective_timeout,
        headers=_headers(),
        http2=False,
    ) as client:
        if method.upper() == "GET":
            response = await asyncio.wait_for(
                client.get(url, params=request_params or None),
                timeout=effective_timeout,
            )
        elif method.upper() == "POST":
            response = await asyncio.wait_for(
                client.post(url, params=request_params or None, data=data),
                timeout=effective_timeout,
            )
        else:
            response = await asyncio.wait_for(
                client.request(method, url, params=request_params or None, data=data),
                timeout=effective_timeout,
            )

    if response.is_error:
        body = " ".join(response.text.split())[:200] or "<empty response body>"
        logger.warning(
            "%s HTTP %s from %s: %s",
            service,
            response.status_code,
            url,
            body,
        )
        response.raise_for_status()
    return response
