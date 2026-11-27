"""
Pata Bolo – Server-side STT engine using sherpa-onnx IndicConformer.

Lazy-loads per language. LRU cache (max 2 recognizers).
Runs inference in a thread pool executor.
"""
from __future__ import annotations

import asyncio
import io
import logging
import struct
import time
from collections import OrderedDict
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_MAX_RECOGNIZERS = 2
_lru_cache: OrderedDict[str, object] = OrderedDict()  # lang -> recognizer
_locks: dict[str, asyncio.Lock] = {}
_load_lock = asyncio.Lock()

STT_PROVIDER = __import__("os").environ.get("STT_PROVIDER", "auto")


def _get_lock(lang: str) -> asyncio.Lock:
    if lang not in _locks:
        _locks[lang] = asyncio.Lock()
    return _locks[lang]


async def get_recognizer(lang: str) -> Optional[object]:
    """
    Lazily load and cache a sherpa-onnx recognizer for the given language.
    Returns None if models aren't available or sherpa-onnx isn't installed.
    """
    if STT_PROVIDER == "browser":
        return None

    # Check cache first
    if lang in _lru_cache:
        _lru_cache.move_to_end(lang)
        return _lru_cache[lang]

    async with _get_lock(lang):
        # Double-check after acquiring lock
        if lang in _lru_cache:
            _lru_cache.move_to_end(lang)
            return _lru_cache[lang]

        recognizer = await asyncio.get_event_loop().run_in_executor(
            None, _load_recognizer, lang
        )

        if recognizer is None:
            return None

        # Evict LRU if needed
        if len(_lru_cache) >= _MAX_RECOGNIZERS:
            evicted_lang, _ = _lru_cache.popitem(last=False)
            logger.info("STT LRU: evicted %s recognizer", evicted_lang)

        _lru_cache[lang] = recognizer
        logger.info("STT: loaded recognizer for lang=%s", lang)
        return recognizer


def _load_recognizer(lang: str) -> Optional[object]:
    """Synchronous model load; called from thread pool."""
    try:
        import sherpa_onnx  # type: ignore
    except ImportError:
        logger.warning("sherpa-onnx not installed; server STT unavailable")
        return None

    from backend.app.model_registry import get_model_path

    model_dir = get_model_path(lang, "stt")
    if model_dir is None:
        logger.info("STT model not ready for lang=%s", lang)
        return None

    model_dir = Path(model_dir)
    model_path = model_dir / "model.int8.onnx"
    tokens_path = model_dir / "tokens.txt"

    if not model_path.exists() or not tokens_path.exists():
        logger.warning("STT model files missing in %s", model_dir)
        return None
    if model_path.stat().st_size < 1024:
        logger.warning("STT model file %s appears corrupted/truncated (%d bytes)", model_path, model_path.stat().st_size)
        return None

    try:
        recognizer = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
            model=str(model_path),
            tokens=str(tokens_path),
            num_threads=2,
            debug=False,
        )
        logger.info("STT recognizer loaded: lang=%s model=%s", lang, model_path)
        return recognizer
    except Exception as exc:
        logger.error("Failed to load STT model for %s: %s", lang, exc)
        return None


def _validate_wav(data: bytes) -> tuple[int, int, int]:
    """
    Validate WAV header. Returns (sample_rate, num_channels, num_samples).
    Raises ValueError on invalid data.
    """
    if len(data) < 44:
        raise ValueError("WAV file too small")
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("Not a valid WAV file")
    # Find 'fmt ' chunk
    idx = 12
    while idx < len(data) - 8:
        chunk_id = data[idx:idx+4]
        chunk_size = struct.unpack_from("<I", data, idx+4)[0]
        if chunk_id == b"fmt ":
            fmt = struct.unpack_from("<HHIIHH", data, idx+8)
            audio_format, num_channels, sample_rate = fmt[0], fmt[1], fmt[2]
            bits_per_sample = fmt[5]
            if audio_format != 1:  # PCM
                raise ValueError(f"Only PCM WAV supported, got format {audio_format}")
            if bits_per_sample != 16:
                raise ValueError(f"Only 16-bit WAV supported, got {bits_per_sample}-bit")
            if num_channels != 1:
                raise ValueError(f"Only mono WAV supported, got {num_channels} channels")
            if sample_rate != 16000:
                raise ValueError(f"Expected 16000 Hz, got {sample_rate} Hz")
        elif chunk_id == b"data":
            num_samples = chunk_size // 2
            return sample_rate, num_channels, num_samples
        idx += 8 + chunk_size
    raise ValueError("No data chunk found in WAV")


def _wav_to_float32(data: bytes) -> list[float]:
    """Convert 16-bit PCM WAV to float32 samples."""
    # Find data chunk
    idx = 12
    while idx < len(data) - 8:
        chunk_id = data[idx:idx+4]
        chunk_size = struct.unpack_from("<I", data, idx+4)[0]
        if chunk_id == b"data":
            pcm = data[idx+8:idx+8+chunk_size]
            samples = struct.unpack(f"<{len(pcm)//2}h", pcm)
            return [s / 32768.0 for s in samples]
        idx += 8 + chunk_size
    raise ValueError("No audio data found")


async def transcribe(lang: str, wav_data: bytes) -> dict:
    """
    Transcribe WAV audio using server STT.

    Returns: {text, ms, engine} or raises if unavailable.
    """
    # Validate WAV
    sample_rate, num_channels, num_samples = _validate_wav(wav_data)
    duration_s = num_samples / sample_rate
    if len(wav_data) > 1 * 1024 * 1024:  # 1 MB
        raise ValueError("WAV file exceeds 1 MB limit")
    if duration_s > 15:
        raise ValueError(f"Audio too long: {duration_s:.1f}s (max 15s)")

    recognizer = await asyncio.wait_for(get_recognizer(lang), timeout=8.0)
    if recognizer is None:
        raise RuntimeError(f"STT model not available for lang={lang}")

    samples = _wav_to_float32(wav_data)

    start = time.perf_counter()
    text = await asyncio.get_event_loop().run_in_executor(
        None, _run_inference, recognizer, samples, sample_rate
    )
    ms = round((time.perf_counter() - start) * 1000)

    return {"text": text.strip(), "ms": ms, "engine": "sherpa-onnx-indicconformer"}


def _run_inference(recognizer: object, samples: list[float], sample_rate: int) -> str:
    """Synchronous inference; runs in thread pool."""
    try:
        import sherpa_onnx  # type: ignore
        stream = recognizer.create_stream()
        stream.accept_waveform(sample_rate, samples)
        recognizer.decode_stream(stream)
        return stream.result.text
    except Exception as exc:
        logger.error("STT inference failed: %s", exc)
        return ""
