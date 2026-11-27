"""
Pata Bolo – Server-side TTS engine using sherpa-onnx MMS VITS ONNX.

Supports:
  - sherpa-mms: MMS Indic VITS ONNX (hi, mr, ta) + Piper English
  - http: Generic HTTP adapter (TTS_HTTP_URL + TTS_HTTP_KEY)
  - browser: Returns 501 → frontend falls back to speechSynthesis

Text preprocessing:
  - Strips emoji
  - Splits into script runs (Latin → English voice, native script → language voice)
  - Spells DIGIPIN codes character-by-character with pauses
  - Caps at 300 chars
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import os
import re
import struct
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

TTS_PROVIDER = os.environ.get("TTS_PROVIDER", "auto")
TTS_HTTP_URL = os.environ.get("TTS_HTTP_URL", "")
TTS_HTTP_KEY = os.environ.get("TTS_HTTP_KEY", "")

def _default_tts_cache() -> Path:
    env = os.environ.get("TTS_CACHE_DIR")
    if env:
        return Path(env)
    docker_data = Path("/app/data")
    if docker_data.is_dir() or os.access("/app", os.W_OK):
        return docker_data / "tts_cache"
    return Path(__file__).resolve().parents[2] / "data" / "tts_cache"


_CACHE_DIR = _default_tts_cache()
_MAX_TEXT = 300

# Pattern to detect DIGIPIN-like codes (3-3-4 or 10 chars mixed alnum)
_DIGIPIN_RE = re.compile(r"\b([A-Z0-9]{3}-[A-Z0-9]{3}-[A-Z0-9]{4}|[A-Z0-9]{10})\b")

# Emoji pattern
_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FFFF"
    "\U00002702-\U000027B0"
    "\U000024C2-\U0001F251"
    "]+",
    flags=re.UNICODE,
)

# Devanagari/Tamil script range
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F\u0A80-\u0AFF\u0B00-\u0B7F\u0B80-\u0BFF]")
_LATIN_RE = re.compile(r"[a-zA-Z]")


def _strip_emoji(text: str) -> str:
    return _EMOJI_RE.sub("", text).strip()


def _expand_digipin(text: str) -> str:
    """Replace DIGIPIN codes with spelled-out characters with commas as pauses."""
    def spell_digipin(m: re.Match) -> str:
        code = m.group(1).replace("-", "")
        return ", ".join(list(code))
    return _DIGIPIN_RE.sub(spell_digipin, text)


def _split_script_runs(text: str) -> list[tuple[str, str]]:
    """
    Split text into (script, segment) pairs.
    script: 'latin' or 'indic'
    """
    runs: list[tuple[str, str]] = []
    current_script: Optional[str] = None
    current_buf = ""

    for char in text:
        if _DEVANAGARI_RE.match(char):
            script = "indic"
        elif _LATIN_RE.match(char):
            script = "latin"
        else:
            script = current_script or "latin"

        if script != current_script:
            if current_buf.strip():
                runs.append((current_script or "latin", current_buf.strip()))
            current_script = script
            current_buf = char
        else:
            current_buf += char

    if current_buf.strip():
        runs.append((current_script or "latin", current_buf.strip()))

    return runs


def _get_tts_cache_path(provider: str, lang: str, text: str) -> Path:
    key = f"{provider}:{lang}:{text}"
    h = hashlib.sha256(key.encode()).hexdigest()
    return _CACHE_DIR / f"{h}.wav"


def get_cached_tts(text: str, lang: str) -> Optional[bytes]:
    """Return cached WAV bytes if present (bypasses concurrency semaphore)."""
    norm = _expand_digipin(_strip_emoji(text)[:_MAX_TEXT])
    provider_key = "sherpa" if TTS_PROVIDER in ("auto", "sherpa-mms") else TTS_PROVIDER
    cache_path = _get_tts_cache_path(provider_key, lang, norm)
    if cache_path.exists():
        try:
            return cache_path.read_bytes()
        except Exception:
            return None
    return None


def _make_silence(duration_ms: int = 300, sample_rate: int = 22050) -> bytes:
    """Create a short silence WAV segment."""
    num_samples = int(sample_rate * duration_ms / 1000)
    pcm = b"\x00\x00" * num_samples
    return _make_wav(pcm, sample_rate)


def _make_wav(pcm_data: bytes, sample_rate: int = 22050) -> bytes:
    """Wrap raw PCM bytes in a WAV container."""
    num_channels = 1
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    data_size = len(pcm_data)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + data_size, b"WAVE",
        b"fmt ", 16, 1, num_channels,
        sample_rate, byte_rate, block_align, bits_per_sample,
        b"data", data_size,
    )
    return header + pcm_data


def _concat_wavs(wavs: list[bytes]) -> bytes:
    """Concatenate multiple WAV files (same sample rate assumed)."""
    if not wavs:
        return _make_silence(0)
    if len(wavs) == 1:
        return wavs[0]

    # Extract PCM from each
    all_pcm = b""
    sample_rate = 22050
    for wav in wavs:
        # Find data chunk
        idx = 12
        while idx < len(wav) - 8:
            chunk_id = wav[idx:idx+4]
            chunk_size = struct.unpack_from("<I", wav, idx+4)[0]
            if chunk_id == b"fmt ":
                sr = struct.unpack_from("<I", wav, idx+12)[0]
                sample_rate = sr
            elif chunk_id == b"data":
                all_pcm += wav[idx+8:idx+8+chunk_size]
            idx += 8 + chunk_size

    return _make_wav(all_pcm, sample_rate)


async def _synthesize_sherpa(text: str, lang: str) -> Optional[bytes]:
    """Synthesize speech with sherpa-onnx."""
    try:
        import sherpa_onnx  # type: ignore
    except ImportError:
        return None

    from backend.app.model_registry import get_model_path

    tts_dir = get_model_path(lang, "tts")
    if tts_dir is None:
        return None

    tts_dir = Path(tts_dir)
    onnx_files = list(tts_dir.glob("*.onnx"))
    if not onnx_files:
        return None

    model_path = onnx_files[0]
    # Look for config (json with same name) or tokens
    config_files = list(tts_dir.glob("*.json"))
    tokens_files = list(tts_dir.glob("tokens.txt"))

    def _run() -> bytes:
        try:
            # Try VITS (MMS Indic style)
            if config_files:
                tts = sherpa_onnx.OfflineTts(
                    sherpa_onnx.OfflineTtsConfig(
                        model=sherpa_onnx.OfflineTtsModelConfig(
                            vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                                model=str(model_path),
                                lexicon="",
                                tokens=str(tokens_files[0]) if tokens_files else "",
                                data_dir="",
                                dict_dir="",
                            ),
                            provider="cpu",
                            debug=False,
                            num_threads=2,
                        ),
                        max_num_sentences=1,
                    )
                )
            else:
                tts = sherpa_onnx.OfflineTts(
                    sherpa_onnx.OfflineTtsConfig(
                        model=sherpa_onnx.OfflineTtsModelConfig(
                            vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                                model=str(model_path),
                                lexicon="",
                                tokens=str(tokens_files[0]) if tokens_files else "",
                            ),
                            provider="cpu",
                            num_threads=2,
                        ),
                    )
                )
            audio = tts.generate(text, sid=0, speed=1.0)
            pcm_bytes = struct.pack(f"<{len(audio.samples)}f", *audio.samples)
            # Convert float32 PCM to int16
            int16 = struct.pack(
                f"<{len(audio.samples)}h",
                *[max(-32768, min(32767, int(s * 32767))) for s in audio.samples]
            )
            return _make_wav(int16, audio.sample_rate)
        except Exception as exc:
            logger.warning("sherpa-onnx TTS synthesis failed: %s", exc)
            return b""

    result = await asyncio.get_event_loop().run_in_executor(None, _run)
    return result if result else None


async def _synthesize_http(text: str, lang: str) -> Optional[bytes]:
    """Call TTS_HTTP_URL adapter."""
    if not TTS_HTTP_URL:
        return None
    try:
        import httpx
        headers = {}
        if TTS_HTTP_KEY:
            headers["Authorization"] = f"Bearer {TTS_HTTP_KEY}"
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                TTS_HTTP_URL,
                json={"text": text, "lang": lang},
                headers=headers,
            )
            if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("audio"):
                return resp.content
    except Exception as exc:
        logger.warning("HTTP TTS failed: %s", exc)
    return None


async def synthesize(text: str, lang: str) -> bytes:
    """
    Main synthesis entry point. Returns WAV bytes.
    Raises RuntimeError with code 501 when no server provider is available.

    Workflow:
      1. Preprocess (strip emoji, expand DIGIPIN, cap length)
      2. Check cache
      3. Try sherpa-mms / http provider
      4. Split into script runs for multi-script synthesis
      5. Cache result
    """
    if TTS_PROVIDER == "browser":
        raise RuntimeError("TTS_PROVIDER=browser; use browser speechSynthesis")

    # Preprocess
    text = _strip_emoji(text)[:_MAX_TEXT]
    text = _expand_digipin(text)

    provider_key = "sherpa" if TTS_PROVIDER in ("auto", "sherpa-mms") else TTS_PROVIDER

    # Check cache
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = _get_tts_cache_path(provider_key, lang, text)
    if cache_path.exists():
        return cache_path.read_bytes()

    # Determine provider
    wav_result: Optional[bytes] = None

    if TTS_PROVIDER in ("auto", "sherpa-mms"):
        from backend.app.model_registry import is_tts_ready

        if lang in ("hi", "mr", "ta") and is_tts_ready(lang):
            # Split into script runs and synthesize each
            runs = _split_script_runs(text)
            wavs: list[bytes] = []
            for script, segment in runs:
                if script == "latin" and segment.strip():
                    # English voice for Latin
                    if is_tts_ready("en"):
                        w = await _synthesize_sherpa(segment, "en")
                    else:
                        w = None
                else:
                    w = await _synthesize_sherpa(segment, lang)
                if w:
                    wavs.append(w)
                    wavs.append(_make_silence(200))  # small pause between runs

            if wavs:
                wav_result = _concat_wavs([w for w in wavs if w])

        elif lang == "en" and is_tts_ready("en"):
            wav_result = await _synthesize_sherpa(text, "en")

    if wav_result is None and TTS_PROVIDER in ("auto", "http"):
        wav_result = await _synthesize_http(text, lang)

    if wav_result is None:
        raise RuntimeError("No server TTS provider available")

    # Cache
    cache_path.write_bytes(wav_result)
    return wav_result


async def prewarm_common_phrases(lang: str) -> None:
    """Pre-synthesize common phrases in the background."""
    COMMON = [
        "DIGIPIN mila",
        "Confirm karein?",
        "Driver ko bhejein?",
        "Jagah nahi mili",
    ]
    for phrase in COMMON:
        try:
            await synthesize(phrase, lang)
        except Exception:
            pass
