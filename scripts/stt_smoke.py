#!/usr/bin/env python3
"""
Pata Bolo – STT smoke test.

Verifies that the sherpa-onnx STT engine can load and produce output.
Run after docker compose build or model download.

Usage:
  python scripts/stt_smoke.py [--lang hi] [--wav path/to/test.wav]
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


def make_silent_wav(duration_s: float = 1.0, sample_rate: int = 16000) -> bytes:
    """Create a silent WAV file for smoke testing."""
    num_samples = int(sample_rate * duration_s)
    pcm = b"\x00\x00" * num_samples
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(pcm), b"WAVE",
        b"fmt ", 16, 1, 1,
        sample_rate, sample_rate * 2, 2, 16,
        b"data", len(pcm),
    )
    return header + pcm


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", default="hi")
    parser.add_argument("--wav", default=None)
    args = parser.parse_args()

    lang = args.lang

    # Check model availability
    try:
        from backend.app.model_registry import get_model_path, _scan_registry
        _scan_registry()
        path = get_model_path(lang, "stt")
    except Exception as exc:
        print(f"❌ Model registry error: {exc}")
        sys.exit(1)

    if path is None:
        print(f"⚠️  No STT model found for lang={lang} in /opt/models or /app/data/models")
        print("   This is OK if models are still downloading. App uses browser STT as fallback.")
        sys.exit(0)

    print(f"✓ STT model found for lang={lang}: {path}")

    # Try loading sherpa-onnx
    try:
        import sherpa_onnx
    except ImportError:
        print("⚠️  sherpa-onnx not installed. Install with: pip install sherpa-onnx")
        sys.exit(0)

    model_path = Path(path) / "model.int8.onnx"
    tokens_path = Path(path) / "tokens.txt"

    if not model_path.exists():
        print(f"❌ model.int8.onnx not found at {model_path}")
        sys.exit(1)
    if not tokens_path.exists():
        print(f"❌ tokens.txt not found at {tokens_path}")
        sys.exit(1)

    try:
        recognizer = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
            model=str(model_path),
            tokens=str(tokens_path),
            num_threads=1,
            debug=False,
        )
        print("✓ Recognizer loaded successfully")
    except Exception as exc:
        print(f"❌ Failed to load recognizer: {exc}")
        sys.exit(1)

    # Run inference on silent audio
    if args.wav:
        with open(args.wav, "rb") as f:
            wav_data = f.read()
    else:
        wav_data = make_silent_wav(1.0)

    try:
        import struct as _struct
        # Extract PCM
        idx = 12
        samples = []
        sr = 16000
        while idx < len(wav_data) - 8:
            cid = wav_data[idx:idx+4]
            csz = _struct.unpack_from("<I", wav_data, idx+4)[0]
            if cid == b"fmt ":
                sr = _struct.unpack_from("<I", wav_data, idx+12)[0]
            elif cid == b"data":
                pcm = wav_data[idx+8:idx+8+csz]
                samples = [s/32768.0 for s in _struct.unpack(f"<{len(pcm)//2}h", pcm)]
            idx += 8 + csz

        stream = recognizer.create_stream()
        stream.accept_waveform(sr, samples)
        recognizer.decode_stream(stream)
        text = stream.result.text
        print(f"✓ Inference OK. Output: '{text}' (empty for silence is expected)")
    except Exception as exc:
        print(f"❌ Inference failed: {exc}")
        sys.exit(1)

    print("\n✅ STT smoke test PASSED")


if __name__ == "__main__":
    main()
