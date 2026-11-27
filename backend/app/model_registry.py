"""
Pata Bolo – Model Registry and State Manager.

Tracks which models are present (baked or volume-mounted) and exposes
per-language/kind state: ready | downloading | unavailable.

Runtime lookup order:
  1. /app/data/models  (volume mount — user-provided or background downloader)
  2. /opt/models       (baked into image)

Never blocks startup. Background downloader fetches missing models after boot.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from enum import Enum
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── Model roots ──────────────────────────────────────────────────────────────
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _default_runtime_models() -> Path:
    env = os.environ.get("RUNTIME_MODELS_DIR")
    if env:
        return Path(env)
    docker_data = Path("/app/data")
    if docker_data.is_dir() or os.access("/app", os.W_OK):
        return docker_data / "models"
    return _REPO_ROOT / "data" / "models"


_RUNTIME_MODELS = _default_runtime_models()
_BAKED_MODELS = Path(os.environ.get("BAKED_MODELS_DIR", "/opt/models"))

LANGS = ("hi", "mr", "ta", "en")
KINDS = ("stt", "tts")


class ModelState(str, Enum):
    ready = "ready"
    downloading = "downloading"
    unavailable = "unavailable"


class ModelInfo:
    def __init__(self, lang: str, kind: str):
        self.lang = lang
        self.kind = kind
        self.state: ModelState = ModelState.unavailable
        self.baked: bool = False
        self.path: Optional[Path] = None

    def to_dict(self) -> dict:
        return {
            "state": self.state.value,
            "baked": self.baked,
            "path": str(self.path) if self.path else None,
        }


# ── Global state ─────────────────────────────────────────────────────────────
_registry: dict[tuple[str, str], ModelInfo] = {}
_downloading: set[tuple[str, str]] = set()


def _resolve_model_path(lang: str, kind: str) -> tuple[Optional[Path], bool]:
    """
    Returns (path, is_baked). Checks RUNTIME first, then BAKED.
    For STT: lang/stt/model.int8.onnx
    For TTS: lang/tts/ directory with at least one .onnx file
    """
    for root, baked in [(_RUNTIME_MODELS, False), (_BAKED_MODELS, True)]:
        if kind == "stt":
            model_path = root / lang / "stt" / "model.int8.onnx"
            tokens_path = root / lang / "stt" / "tokens.txt"
            # Also check flat structure (some repos)
            if not model_path.exists():
                model_path = root / lang / "model.int8.onnx"
                tokens_path = root / lang / "tokens.txt"
            if model_path.exists() and tokens_path.exists():
                return model_path.parent, baked
        elif kind == "tts":
            tts_dir = root / lang / "tts"
            if tts_dir.is_dir():
                onnx_files = list(tts_dir.glob("*.onnx"))
                if onnx_files:
                    return tts_dir, baked
            # Also check for piper voice files directly
            piper_path = root / lang / "tts"
            if piper_path.is_dir() and any(piper_path.glob("*.onnx")):
                return piper_path, baked
    return None, False


def _scan_registry() -> None:
    """Scan filesystem and update registry states."""
    for lang in LANGS:
        for kind in KINDS:
            key = (lang, kind)
            if key not in _registry:
                _registry[key] = ModelInfo(lang, kind)

            info = _registry[key]
            path, baked = _resolve_model_path(lang, kind)
            if path:
                info.state = ModelState.ready
                info.baked = baked
                info.path = path
            elif key in _downloading:
                info.state = ModelState.downloading
            else:
                info.state = ModelState.unavailable
                info.baked = False
                info.path = None


def get_model_info(lang: str, kind: str) -> ModelInfo:
    """Get current state for a model."""
    key = (lang, kind)
    if key not in _registry:
        _registry[key] = ModelInfo(lang, kind)
        _scan_registry()
    return _registry[key]


def get_model_path(lang: str, kind: str) -> Optional[Path]:
    """Return ready model directory, or None."""
    info = get_model_info(lang, kind)
    if info.state == ModelState.ready:
        return info.path
    return None


def is_stt_ready(lang: str) -> bool:
    return get_model_info(lang, "stt").state == ModelState.ready


def is_tts_ready(lang: str) -> bool:
    return get_model_info(lang, "tts").state == ModelState.ready


def all_model_states() -> dict:
    _scan_registry()
    result: dict[str, dict] = {}
    for lang in LANGS:
        result[lang] = {}
        for kind in KINDS:
            result[lang][kind] = _registry[(lang, kind)].to_dict()
    return result


async def _background_downloader() -> None:
    """
    Download any missing models in the background after startup.
    Writes to RUNTIME_MODELS_DIR (a volume, not the baked /opt/models).
    """
    _scan_registry()
    missing = [
        (lang, kind)
        for lang in LANGS
        for kind in KINDS
        if _registry.get((lang, kind), ModelInfo(lang, kind)).state == ModelState.unavailable
    ]

    if not missing:
        logger.info("All models present — no background download needed")
        return

    logger.info("Background download: %d missing model(s): %s", len(missing),
                [(l, k) for l, k in missing])

    _RUNTIME_MODELS.mkdir(parents=True, exist_ok=True)

    # Build lang/kind filters
    langs = ",".join(sorted({l for l, _ in missing}))
    kinds = ",".join(sorted({k for _, k in missing}))

    for lang, kind in missing:
        _downloading.add((lang, kind))
        if (lang, kind) in _registry:
            _registry[(lang, kind)].state = ModelState.downloading

    try:
        script = _REPO_ROOT / "scripts" / "download_models.py"
        if not script.exists():
            logger.warning("download_models.py not found; skipping background download")
            return

        proc = await asyncio.create_subprocess_exec(
            "python", str(script),
            "--lang", langs,
            "--kind", kinds,
            "--target", str(_RUNTIME_MODELS),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=600)
        logger.info("Background downloader output:\n%s", stdout.decode()[-2000:])
        if stderr:
            logger.warning("Background downloader stderr:\n%s", stderr.decode()[-500:])
    except asyncio.TimeoutError:
        logger.warning("Background model download timed out")
    except Exception as exc:
        logger.warning("Background model download error: %s", exc)
    finally:
        for lang, kind in missing:
            _downloading.discard((lang, kind))
        _scan_registry()
        ready = sum(1 for l, k in missing if _registry.get((l, k), ModelInfo(l, k)).state == ModelState.ready)
        logger.info("Background download complete: %d/%d newly ready", ready, len(missing))


async def warmup_hindi_stt() -> None:
    """Warm up the Hindi STT recognizer so the first request is fast."""
    try:
        # Import here to avoid circular
        from backend.app.stt_engine import get_recognizer  # type: ignore[attr-defined]
        logger.info("Warming up Hindi STT recognizer...")
        await get_recognizer("hi")
        logger.info("Hindi STT warm-up complete")
    except Exception as exc:
        logger.warning("STT warm-up skipped: %s", exc)


async def startup() -> None:
    """Call from FastAPI lifespan to initialise registry and start background tasks."""
    logger.info("ModelRegistry: scanning filesystem...")
    _scan_registry()

    ready_count = sum(
        1 for lang in LANGS for kind in KINDS
        if _registry.get((lang, kind), ModelInfo(lang, kind)).state == ModelState.ready
    )
    logger.info("ModelRegistry: %d models ready on startup", ready_count)

    # Start background downloader (never blocks; skip during pytest or when disabled)
    if not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("DISABLE_MODEL_DOWNLOAD") != "1":
        asyncio.create_task(_background_downloader(), name="model-downloader")

    # Warm up Hindi STT (skip during pytest so tests stay fast and isolated)
    stt_provider = os.environ.get("STT_PROVIDER", "auto")
    if (
        not os.environ.get("PYTEST_CURRENT_TEST")
        and stt_provider in ("auto", "server")
        and is_stt_ready("hi")
    ):
        asyncio.create_task(warmup_hindi_stt(), name="stt-warmup")
