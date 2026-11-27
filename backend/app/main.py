"""
Pata Bolo – FastAPI application entry point.
Serves the React SPA from /app/static (or local frontend/dist) and mounts all API routers.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.routes import health, resolve, confirm, decode, guide, arrived, memory
from backend.app.routes import stt, tts, models as models_route
from backend.app.middleware import SecurityHeadersMiddleware, RateLimitMiddleware, LoggingMiddleware

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Startup: initialise model registry and start background tasks."""
    try:
        from backend.app.model_registry import startup as model_startup
        await model_startup()
    except Exception as exc:
        logger.warning("Model registry startup failed (non-fatal): %s", exc)

    # Pre-warm TTS cache for common phrases in background
    try:
        import asyncio
        from backend.app.tts_engine import prewarm_common_phrases, TTS_PROVIDER
        if TTS_PROVIDER != "browser":
            asyncio.create_task(prewarm_common_phrases("hi"), name="tts-prewarm")
    except Exception as exc:
        logger.warning("TTS prewarm skipped: %s", exc)

    yield
    # Shutdown (nothing to clean up for now)


app = FastAPI(
    title="Pata Bolo API",
    description="India's voice address — spoken landmarks to a map pin and driver guidance.",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(LoggingMiddleware)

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
