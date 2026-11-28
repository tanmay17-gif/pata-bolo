"""Shared HTTP policy for Overpass, Nominatim, and Photon requests."""
from __future__ import annotations

import asyncio
import logging
import time
import weakref
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

from backend.app.config import settings
from backend.app.deadline import Deadline

logger = logging.getLogger(__name__)
# Nominatim's usage policy is an absolute maximum of 1 request/second.
# Photon (komoot) asks only for fair use; it is bounded by upstream_semaphore instead.
_RATE_LIMITED_SERVICES = {"nominatim"}
_MIN_INTERVAL_SECONDS = 1.0
_loop_states: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
# One pooled client per event loop: keep-alive avoids a TLS handshake per lookup.
_loop_clients: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _shared_client() -> httpx.AsyncClient:
    """Return the pooled client for the running loop, rebuilding it if httpx was re-bound (tests)."""
    loop = asyncio.get_running_loop()
    factory = httpx.AsyncClient
    entry = _loop_clients.get(loop)
    if entry is not None and entry[0] is factory and not entry[1].is_closed:
        return entry[1]
    client = factory(
        headers=_headers(),
        http2=False,
        limits=httpx.Limits(max_connections=16, max_keepalive_connections=8, keepalive_expiry=60.0),
    )
    _loop_clients[loop] = (factory, client)
    return client


async def close_shared_client() -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    entry = _loop_clients.pop(loop, None)
    if entry is not None and not entry[1].is_closed:
        await entry[1].aclose()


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
    trace: Optional[list[dict[str, Any]]] = None,
) -> httpx.Response:
    """Issue one OSM-family request with shared headers and service policy."""
    started = time.perf_counter()
    endpoint = urlsplit(url)
    endpoint_label = f"{endpoint.scheme}://{endpoint.netloc}{endpoint.path}"
    response: Optional[httpx.Response] = None
    try:
        await _throttle(service, deadline)
        effective_timeout = min(timeout, 4.0)
        if deadline is not None:
            effective_timeout = deadline.timeout_for(effective_timeout)
        request_params = dict(params or {})
        if service == "nominatim":
            email = settings.nominatim_email.strip() or settings.contact_email.strip()
            if email:
                request_params.setdefault("email", email)

        client = _shared_client()
        response = await asyncio.wait_for(
            client.request(
                method.upper(),
                url,
                params=request_params or None,
                data=data,
                headers=_headers(),
                timeout=effective_timeout,
            ),
            timeout=effective_timeout,
        )

        body = " ".join(response.text.split())[:200] if response.is_error else ""
        if response.is_error:
            logger.warning(
                "%s HTTP %s from %s: %s",
                service,
                response.status_code,
                endpoint_label,
                body or "<empty response body>",
            )
        if trace is not None and not response.is_error:
            trace.append({
                "step": "upstream_http",
                "ms": round((time.perf_counter() - started) * 1000, 1),
                "detail": f"{service} HTTP {response.status_code}",
                "data": {
                    "service": service,
                    "method": method.upper(),
                    "endpoint": endpoint_label,
                    "http_status": response.status_code,
                    "timeout": False,
                    "error_body": body or None,
                },
            })
        if response.is_error:
            response.raise_for_status()
        return response
    except BaseException as exc:
        if trace is not None and not isinstance(exc, asyncio.CancelledError):
            error_response = getattr(exc, "response", None)
            response_body = (
                " ".join(error_response.text.split())[:200]
                if error_response is not None and error_response.is_error
                else ""
            )
            trace.append({
                "step": "upstream_http",
                "ms": round((time.perf_counter() - started) * 1000, 1),
                "detail": f"{service} request failed: {type(exc).__name__}",
                "data": {
                    "service": service,
                    "method": method.upper(),
                    "endpoint": endpoint_label,
                    "http_status": error_response.status_code if error_response is not None else None,
                    "timeout": isinstance(exc, (httpx.TimeoutException, TimeoutError, asyncio.TimeoutError)),
                    "error": type(exc).__name__,
                    "error_body": response_body or None,
                },
            })
        raise
