"""
Pata Bolo – FastAPI application entry point.
Serves the React SPA from /app/static (or local frontend/dist) and mounts all API routers.
"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.app.middleware import LoggingMiddleware, RateLimitMiddleware, SecurityHeadersMiddleware
from backend.app.routes import arrived, call, confirm, decode, guide, health, memory, resolve
from backend.app.routes import admin, community, models as models_route, stt, tts

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB cap


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Startup: initialise model registry and start background tasks."""
    try:
        from backend.app.model_registry import startup as model_startup
        await model_startup()
    except Exception as exc:
        logger.warning("Model registry startup failed (non-fatal): %s", exc)

    try:
        from backend.app.tts_engine import TTS_PROVIDER, prewarm_common_phrases
        if TTS_PROVIDER != "browser":
            asyncio.create_task(prewarm_common_phrases("hi"), name="tts-prewarm")
    except Exception as exc:
        logger.warning("TTS prewarm skipped: %s", exc)

    try:
        from backend.app.memory import daily_backup_loop
        asyncio.create_task(daily_backup_loop(), name="sqlite-backup")
    except Exception as exc:
        logger.warning("SQLite backup task skipped: %s", exc)

    yield


app = FastAPI(
    title="Pata Bolo API",
    description="India's voice address — spoken landmarks to a map pin and driver guidance.",
    version="2.0.0",
    lifespan=lifespan,
)

# Restrict CORS to configured origins or local dev; same-origin works without CORS
_cors_env = os.environ.get("CORS_ORIGINS", "")
_cors_origins = (
    [o.strip() for o in _cors_env.split(",") if o.strip()]
    if _cors_env
    else [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(LoggingMiddleware)


@app.middleware("http")
async def body_size_cap_middleware(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_BODY_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Request body too large (max 2 MB)"},
                )
        except ValueError:
            pass
    return await call_next(request)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Never leak stack traces or internal errors to clients."""
    logger.error("Unhandled error on %s %s: %s", request.method, request.url.path, type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected error occurred. Please try again."},
    )


# ── API routers ──────────────────────────────────────────────────────────────
app.include_router(health.router, prefix="/api")
app.include_router(resolve.router, prefix="/api")
app.include_router(confirm.router, prefix="/api")
app.include_router(decode.router, prefix="/api")
app.include_router(guide.router, prefix="/api")
app.include_router(arrived.router, prefix="/api")
app.include_router(memory.router, prefix="/api")
app.include_router(stt.router, prefix="/api")
app.include_router(tts.router, prefix="/api")
app.include_router(models_route.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(call.router, prefix="/api")
app.include_router(community.router, prefix="/api")

# ── Static frontend (built React app) ───────────────────────────────────────
_DOCKER_STATIC = Path("/app/static")
_LOCAL_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
STATIC_DIR = _DOCKER_STATIC if _DOCKER_STATIC.is_dir() else _LOCAL_DIST


def _setup_static(application: FastAPI, static_dir: Path) -> None:
    if not static_dir.is_dir():
        @application.get("/", include_in_schema=False)
        async def root() -> dict:
            return {"message": "Pata Bolo API is running. Frontend not built yet."}
        return

    assets_dir = static_dir / "assets"
    if assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    resolved_root = static_dir.resolve()

    @application.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> FileResponse:
        """Serve static assets when present, otherwise index.html for SPA routes."""
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if full_path:
            candidate = (resolved_root / full_path).resolve()
            if str(candidate).startswith(str(resolved_root)) and candidate.is_file():
                return FileResponse(str(candidate))
        return FileResponse(str(resolved_root / "index.html"))


_setup_static(app, STATIC_DIR)
