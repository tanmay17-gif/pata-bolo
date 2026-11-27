#!/usr/bin/env python3
"""
Pata Bolo – Model downloader (build-time and runtime).

Downloads STT and TTS models from Hugging Face (or mirror).
Always exits 0. Writes MANIFEST.json with per-file success/failure.
On first download (sha256 unknown), computes hash and appends to docs/model-hashes.txt.

Usage:
  python scripts/download_models.py [--lang hi,mr,ta,en] [--kind stt,tts] [--target /opt/models]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import time
import zipfile
from pathlib import Path
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("download_models")

REPO_ROOT = Path(__file__).resolve().parent.parent
MODELS_JSON = REPO_ROOT / "backend" / "models.json"
DOCS_DIR = REPO_ROOT / "docs"
TOTAL_TIMEOUT = int(os.environ.get("DOWNLOAD_TIMEOUT", "600"))  # 10 min
PER_FILE_TIMEOUT = int(os.environ.get("FILE_TIMEOUT", "300"))   # 5 min
MAX_RETRIES = 3
MIRROR_URL = os.environ.get("MODEL_MIRROR_URL", "")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_hf_file(repo: str, filename: str, target: Path, revision: str = "main",
                     is_dataset: bool = False, timeout: int = PER_FILE_TIMEOUT) -> Optional[Path]:
    """Download a single file from HuggingFace Hub with retries."""
    try:
        from huggingface_hub import hf_hub_download
    except ImportError:
        logger.warning("huggingface_hub not installed; skipping HF download")
        return None

    out_path = target / filename
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if out_path.exists():
        logger.info("Already present: %s", filename)
        return out_path

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            logger.info("Downloading [attempt %d/%d]: %s from %s", attempt, MAX_RETRIES, filename, repo)
            result = hf_hub_download(
                repo_id=repo,
                filename=filename,
                repo_type="dataset" if is_dataset else "model",
                revision=revision,
                local_dir=str(target),
                local_dir_use_symlinks=False,
            )
            logger.info("OK: %s -> %s", filename, result)
            return Path(result)
        except Exception as exc:
            logger.warning("Attempt %d failed: %s", attempt, exc)
            if attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)

    return None


def download_mirror_file(url: str, target: Path) -> Optional[Path]:
    """Download from a mirror URL."""
    try:
        import urllib.request
        filename = url.split("/")[-1]
        out_path = target / filename
        if out_path.exists():
            return out_path
        logger.info("Downloading from mirror: %s", url)
        urllib.request.urlretrieve(url, str(out_path))
        return out_path
    except Exception as exc:
        logger.warning("Mirror download failed: %s", exc)
        return None


def extract_itpack(pack_path: Path, target: Path, lang: str) -> bool:
    """Extract .itpack zip, read manifest.json, copy ONNX + tokens to target/lang/tts/."""
    try:
        with zipfile.ZipFile(pack_path, "r") as zf:
            names = zf.namelist()
            manifest_name = next((n for n in names if n.endswith("manifest.json")), None)
            if manifest_name:
                manifest = json.loads(zf.read(manifest_name))
                logger.info("itpack manifest: %s", manifest)

            out_dir = target / lang / "tts"
            out_dir.mkdir(parents=True, exist_ok=True)

            for name in names:
                if name.endswith(".onnx") or name.endswith("tokens.txt") or name.endswith(".json"):
                    dest = out_dir / Path(name).name
                    if not dest.exists():
                        with zf.open(name) as src, dest.open("wb") as dst:
                            dst.write(src.read())
                        logger.info("Extracted: %s -> %s", name, dest)
        return True
    except Exception as exc:
        logger.warning("Failed to extract %s: %s", pack_path, exc)
        return False


def verify_sha256(path: Path, expected: str) -> bool:
    if not expected:
        return True
    actual = sha256_file(path)
    if actual != expected:
        logger.error("SHA256 mismatch for %s: expected %s got %s", path.name, expected, actual)
        return False
    return True


def record_hash(lang: str, kind: str, filename: str, path: Path) -> None:
    """Record computed sha256 to docs/model-hashes.txt."""
    h = sha256_file(path)
    DOCS_DIR.mkdir(exist_ok=True)
    hash_file = DOCS_DIR / "model-hashes.txt"
    line = f"{lang}/{kind}/{filename}  {h}\n"
    existing = hash_file.read_text() if hash_file.exists() else ""
    if h not in existing:
        with hash_file.open("a") as f:
            f.write(line)
        logger.info("Recorded hash: %s = %s", filename, h)


def process_lang_kind(lang: str, kind: str, spec: dict, target: Path,
                      manifest: dict, deadline: float) -> None:
    if time.time() > deadline:
        logger.warning("Timeout reached; skipping %s/%s", lang, kind)
        manifest[f"{lang}/{kind}"] = "timeout"
        return

    sources = spec.get("sources", [])
    expected_sha256 = spec.get("sha256", {})

    for source in sources:
        if time.time() > deadline:
            break
        src_type = source.get("type", "huggingface")
        is_dataset = source.get("is_dataset", False)
        repo = source.get("repo", spec.get("hf_repo", ""))
        filenames = source.get("filenames", spec.get("filenames", []))
        remap = source.get("remap", {})

        success = True
        downloaded_paths = []

        for filename in filenames:
            mapped = remap.get(filename, filename)  # target path
            out_path = target / lang / kind.lower() if kind == "stt" else target
            out_path.mkdir(parents=True, exist_ok=True)

            # For TTS itpack files, download to temp then extract
            if filename.endswith(".itpack"):
                tmp_path = target / "_tmp" / filename
                tmp_path.parent.mkdir(parents=True, exist_ok=True)
                dl = download_hf_file(repo, filename, tmp_path.parent,
                                      revision=spec.get("revision", "main"),
                                      is_dataset=is_dataset)
                if dl and dl.exists():
                    ok = extract_itpack(dl, target, lang)
                    if not ok:
                        success = False
                else:
                    success = False
                continue

            # STT files: download into target/lang/stt/
            if kind == "stt":
                dest_dir = target / mapped.rsplit("/", 1)[0] if "/" in mapped else target / lang / "stt"
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_file = target / mapped

                if dest_file.exists():
                    downloaded_paths.append(dest_file)
                    continue

                dl = download_hf_file(repo, filename, target,
                                      revision=spec.get("revision", "main"),
                                      is_dataset=is_dataset)
                if dl and dl.exists():
                    # Verify sha256
                    fname_key = filename.split("/")[-1]
                    exp = expected_sha256.get(fname_key, "")
                    if exp and not verify_sha256(dl, exp):
                        dl.unlink(missing_ok=True)
                        success = False
                        continue
                    if not exp:
                        record_hash(lang, kind, filename, dl)
                    downloaded_paths.append(dl)
                else:
                    success = False

        if success:
            manifest[f"{lang}/{kind}"] = "ok"
            logger.info("SUCCESS: %s/%s", lang, kind)
            return

    if f"{lang}/{kind}" not in manifest:
        manifest[f"{lang}/{kind}"] = "failed"
        logger.warning("FAILED: %s/%s — will use browser fallback", lang, kind)


def main() -> None:
    parser = argparse.ArgumentParser(description="Download Pata Bolo models")
    parser.add_argument("--lang", default="hi,mr,ta,en", help="Comma-separated languages")
    parser.add_argument("--kind", default="stt,tts", help="Comma-separated kinds")
    parser.add_argument("--target", default=os.environ.get("MODELS_DIR", "/opt/models"),
                        help="Target directory")
    args = parser.parse_args()

    langs = [l.strip() for l in args.lang.split(",")]
    kinds = [k.strip() for k in args.kind.split(",")]
    target = Path(args.target)
    target.mkdir(parents=True, exist_ok=True)

    with MODELS_JSON.open() as f:
        models_config = json.load(f)

    manifest: dict = {}
    deadline = time.time() + TOTAL_TIMEOUT

    for lang in langs:
        lang_cfg = models_config.get(lang, {})
        for kind in kinds:
            kind_cfg = lang_cfg.get(kind)
            if not kind_cfg:
                logger.info("No config for %s/%s", lang, kind)
                manifest[f"{lang}/{kind}"] = "no_config"
                continue
            process_lang_kind(lang, kind, kind_cfg, target, manifest, deadline)

    # Write MANIFEST.json
    manifest_path = target / "MANIFEST.json"
    with manifest_path.open("w") as f:
        json.dump(manifest, f, indent=2)

    total = len(manifest)
    ok = sum(1 for v in manifest.values() if v == "ok")
    failed = sum(1 for v in manifest.values() if v == "failed")

    print("\n" + "=" * 60)
    print(f"Model download summary: {ok}/{total} OK, {failed} failed")
    for key, val in manifest.items():
        status = "✓" if val == "ok" else ("✗" if val == "failed" else "·")
        print(f"  {status} {key}: {val}")
    print("=" * 60)

    if failed > 0:
        print(f"\nWARNING: {failed} model(s) unavailable. App will fall back to browser STT/TTS.")
    print("Download script complete (exit 0).\n")


if __name__ == "__main__":
    main()
