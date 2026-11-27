#!/usr/bin/env python3
"""
Pata Bolo – Model downloader (build-time and runtime).

Downloads STT and TTS models from Hugging Face, then GitHub Release mirror
(MODEL_MIRROR_URL), or skips with a warning. Always exits 0.
Writes MANIFEST.json with per-file success/failure.
On first download (sha256 unknown), computes hash and appends to docs/model-hashes.txt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import time
import urllib.request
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
MIRROR_URL = os.environ.get("MODEL_MIRROR_URL", "").rstrip("/")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_hf_file(
    repo: str,
    filename: str,
    target: Path,
    revision: str = "main",
    is_dataset: bool = False,
) -> Optional[Path]:
    """Download a single file from HuggingFace Hub with retries."""
    try:
        from huggingface_hub import hf_hub_download
    except ImportError:
        logger.warning("huggingface_hub not installed; skipping HF download")
        return None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            logger.info("HF download [attempt %d/%d]: %s from %s", attempt, MAX_RETRIES, filename, repo)
            result = hf_hub_download(
                repo_id=repo,
                filename=filename,
                repo_type="dataset" if is_dataset else "model",
                revision=revision,
                local_dir=str(target),
                local_dir_use_symlinks=False,
            )
            return Path(result)
        except Exception as exc:
            logger.warning("Attempt %d failed: %s", attempt, exc)
            if attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)

    return None


def download_mirror_file(url: str, dest: Path) -> Optional[Path]:
    """Download a file from a mirror URL with timeout."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            logger.info("Mirror download [attempt %d/%d]: %s", attempt, MAX_RETRIES, url)
            with urllib.request.urlopen(url, timeout=PER_FILE_TIMEOUT) as resp:
                with dest.open("wb") as out:
                    shutil.copyfileobj(resp, out)
            return dest
        except Exception as exc:
            logger.warning("Mirror attempt %d failed: %s", attempt, exc)
            dest.unlink(missing_ok=True)
            if attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)
    return None


def extract_itpack(pack_path: Path, target: Path, lang: str) -> list[Path]:
    """Extract .itpack zip, read manifest.json, copy ONNX + tokens to target/lang/tts/."""
    extracted: list[Path] = []
    try:
        with zipfile.ZipFile(pack_path, "r") as zf:
            names = zf.namelist()
            manifest_name = next((n for n in names if n.endswith("manifest.json")), None)
            if manifest_name:
                manifest = json.loads(zf.read(manifest_name))
                logger.info("itpack manifest (%s): %s", lang, manifest)

            out_dir = target / lang / "tts"
            out_dir.mkdir(parents=True, exist_ok=True)

            for name in names:
                if name.endswith(".onnx") or name.endswith("tokens.txt") or name.endswith(".json"):
                    dest = out_dir / Path(name).name
                    if not dest.exists():
                        with zf.open(name) as src, dest.open("wb") as dst:
                            dst.write(src.read())
                    extracted.append(dest)
    except Exception as exc:
        logger.warning("Failed to extract %s: %s", pack_path, exc)
    return extracted


def verify_sha256(path: Path, expected: str) -> bool:
    if not expected:
        return True
    actual = sha256_file(path)
    if actual != expected:
        logger.error("SHA256 mismatch for %s: expected %s got %s", path.name, expected, actual)
        return False
    return True


def record_hash(lang: str, kind: str, filename: str, path: Path) -> None:
    """Compute sha256 on first download, log it, and append to docs/model-hashes.txt."""
    h = sha256_file(path)
    logger.info("SHA256 %s/%s/%s = %s", lang, kind, filename, h)
    try:
        DOCS_DIR.mkdir(exist_ok=True)
        hash_file = DOCS_DIR / "model-hashes.txt"
        line = f"{lang}/{kind}/{filename}  {h}\n"
        existing = hash_file.read_text() if hash_file.exists() else ""
        if line not in existing:
            with hash_file.open("a") as f:
                f.write(line)
    except Exception:
        pass


def _build_sources(spec: dict) -> list[dict]:
    """Return ordered sources: configured HF sources -> optional GitHub mirror."""
    sources = list(spec.get("sources", []))
    mirror_base = MIRROR_URL or spec.get("mirror_url", "").rstrip("/")
    if mirror_base:
        sources.append({
            "type": "mirror",
            "base_url": mirror_base,
            "filenames": spec.get("filenames", []),
        })
    return sources


def process_lang_kind(
    lang: str,
    kind: str,
    spec: dict,
    target: Path,
    manifest: dict,
    deadline: float,
) -> None:
    if time.time() > deadline:
        logger.warning("Timeout reached; skipping %s/%s", lang, kind)
        manifest[f"{lang}/{kind}"] = "timeout"
        return

    sources = _build_sources(spec)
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
        for filename in filenames:
            mapped = remap.get(filename, filename)
            basename = Path(mapped).name
            exp = expected_sha256.get(basename, "") or expected_sha256.get(filename, "")

            if filename.endswith(".itpack"):
                tmp_dir = target / "_tmp"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                if src_type == "mirror":
                    dl = download_mirror_file(
                        f"{source['base_url']}/{Path(filename).name}",
                        tmp_dir / Path(filename).name,
                    )
                else:
                    dl = download_hf_file(
                        repo, filename, tmp_dir,
                        revision=spec.get("revision", "main"),
                        is_dataset=is_dataset,
                    )
                if dl and dl.exists():
                    if exp and not verify_sha256(dl, exp):
                        dl.unlink(missing_ok=True)
                        success = False
                        continue
                    if not exp:
                        record_hash(lang, kind, filename, dl)
                    extracted = extract_itpack(dl, target, lang)
                    if not extracted:
                        success = False
                else:
                    success = False
                continue

            # Regular file (STT model/tokens OR English Piper TTS .onnx / .json)
            if kind == "stt":
                # Keep inside target/<lang>/stt/<basename>
                dest_file = target / lang / "stt" / basename
            else:
                dest_file = target / lang / "tts" / basename

            dest_file.parent.mkdir(parents=True, exist_ok=True)
            if dest_file.exists():
                continue

            if src_type == "mirror":
                dl = download_mirror_file(
                    f"{source['base_url']}/{lang}/{kind}/{basename}",
                    dest_file,
                )
            else:
                dl_tmp = target / "_hf_dl"
                dl = download_hf_file(
                    repo, filename, dl_tmp,
                    revision=spec.get("revision", "main"),
                    is_dataset=is_dataset,
                )
                if dl and dl.exists():
                    shutil.copy2(dl, dest_file)
                    dl = dest_file

            if dl and dest_file.exists():
                if exp and not verify_sha256(dest_file, exp):
                    dest_file.unlink(missing_ok=True)
                    success = False
                    continue
                if not exp:
                    record_hash(lang, kind, basename, dest_file)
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
    parser.add_argument(
        "--target",
        default=os.environ.get("MODELS_DIR", "/opt/models"),
        help="Target directory",
    )
    args = parser.parse_args()

    langs = [l.strip() for l in args.lang.split(",") if l.strip()]
    kinds = [k.strip() for k in args.kind.split(",") if k.strip()]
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
                manifest[f"{lang}/{kind}"] = "no_config"
                continue
            process_lang_kind(lang, kind, kind_cfg, target, manifest, deadline)

    manifest_path = target / "MANIFEST.json"
    with manifest_path.open("w") as f:
        json.dump(manifest, f, indent=2)

    total = len(manifest)
    ok = sum(1 for v in manifest.values() if v == "ok")
    failed = sum(1 for v in manifest.values() if v == "failed")

    print("\n" + "=" * 60)
    print(f"Model download summary: {ok}/{total} OK, {failed} failed")
    for key, val in manifest.items():
        status = "OK" if val == "ok" else ("FAIL" if val == "failed" else val)
        print(f"  [{status}] {key}")
    print("=" * 60)


if __name__ == "__main__":
    main()
