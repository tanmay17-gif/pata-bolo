"""
In-memory sliding-window rate limiter for Pata Bolo.

Per-IP limits (configurable):
  - /api/stt    20/min
  - /api/tts    60/min
  - /api/resolve 30/min
  - /api/guide  30/min
  - writes (confirm, arrived) 20/min

Trusts CF-Connecting-IP when TRUST_CF_HEADERS=1.
Returns 429 with Retry-After header when limit exceeded.
"""
from __future__ import annotations

import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

TRUST_CF = os.environ.get("TRUST_CF_HEADERS", "").lower() in ("1", "true")
TRUST_PROXY = os.environ.get("TRUST_PROXY_HEADERS", "").lower() in ("1", "true")

# (endpoint_prefix, max_requests, window_seconds)
_LIMITS: list[Tuple[str, int, int]] = [
    ("/api/stt",     20, 60),
    ("/api/tts",     60, 60),
    ("/api/resolve", 30, 60),
    ("/api/call",    60, 60),
    ("/api/guide",   30, 60),
    ("/api/confirm", 20, 60),
    ("/api/prefetch", 10, 60),
    ("/api/arrived", 20, 60),
]

_DEFAULT_LIMIT = (120, 60)  # other API endpoints

# ip -> deque of timestamps
_buckets: Dict[str, Deque[float]] = defaultdict(deque)
# key = "ip:prefix"
_rate_data: Dict[str, Deque[float]] = defaultdict(deque)


def _get_client_ip(request: Request) -> str:
    if TRUST_CF:
        cf_ip = request.headers.get("CF-Connecting-IP")
        if cf_ip:
            return cf_ip
    # X-Forwarded-For is client-controlled; honour it only behind a trusted proxy,
    # otherwise any client could rotate it to get a fresh rate-limit bucket.
    if TRUST_PROXY:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def _check_limit(key: str, max_req: int, window_s: int) -> Tuple[bool, int]:
    """Returns (allowed, retry_after_seconds)."""
    now = time.monotonic()
    cutoff = now - window_s
    dq = _rate_data[key]

    # Slide window
    while dq and dq[0] < cutoff:
        dq.popleft()

    if len(dq) >= max_req:
        oldest = dq[0]
        retry_after = max(1, int(oldest + window_s - now) + 1)
        return False, retry_after

    dq.append(now)
    return True, 0


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)

        ip = _get_client_ip(request)

        # Find matching limit
        max_req, window_s = _DEFAULT_LIMIT
        prefix_match = ""
        for prefix, m, w in _LIMITS:
            if path.startswith(prefix):
                if len(prefix) > len(prefix_match):
                    prefix_match, max_req, window_s = prefix, m, w

        key = f"{ip}:{prefix_match or 'default'}"
        allowed, retry_after = _check_limit(key, max_req, window_s)

        if not allowed:
            return Response(
                content='{"error":"Rate limit exceeded","fallback":"browser"}',
                status_code=429,
                media_type="application/json",
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(max_req),
                    "X-RateLimit-Window": str(window_s),
                },
            )

        return await call_next(request)
