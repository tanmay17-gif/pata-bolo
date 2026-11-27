"""JSON structured request logging middleware + metrics recording."""
from __future__ import annotations

import json
import logging
import time
import uuid

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from backend.app.metrics import metrics

logger = logging.getLogger("patabolo.access")


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = str(uuid.uuid4())[:8]
        start = time.perf_counter()

        response = await call_next(request)

        dur_ms = round((time.perf_counter() - start) * 1000)
        path = request.url.path

        # Never log transcript/audio/coordinate data
        metrics.record_request(path, response.status_code, float(dur_ms))
        logger.info(
            json.dumps({
                "req": request_id,
                "method": request.method,
                "path": path,
                "status": response.status_code,
                "dur_ms": dur_ms,
            })
        )
        response.headers["X-Request-Id"] = request_id
        return response
