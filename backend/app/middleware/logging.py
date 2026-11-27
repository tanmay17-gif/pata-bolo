"""JSON structured request logging middleware."""
from __future__ import annotations

import logging
import time
import uuid

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("patabolo.access")


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = str(uuid.uuid4())[:8]
        start = time.perf_counter()

        response = await call_next(request)

        dur_ms = round((time.perf_counter() - start) * 1000)
        path = request.url.path

        # Never log transcript/audio/coordinate data
        safe_path = path if not any(
            path.startswith(p) for p in ("/api/stt", "/api/tts", "/api/resolve", "/api/confirm")
        ) else path  # only log path, not body

        logger.info(
            "req=%s method=%s path=%s status=%d dur_ms=%d",
            request_id, request.method, safe_path, response.status_code, dur_ms,
        )
        response.headers["X-Request-Id"] = request_id
        return response
