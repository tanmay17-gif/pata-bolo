"""
Signed driver share links for Pata Bolo.

Format: /d/{digipin}?l={lang}&t={phrase}&exp={unix}&sig={hmac_hex}

- exp: unix timestamp when link expires
- sig: HMAC-SHA256(key, f"{digipin}:{exp}:{lang}")
- TTL default: 6 hours (DRIVER_LINK_TTL_HOURS)
- Key: auto-generated and stored in /app/data/link_secret.key (volume)
  Fallback: DRIVER_LINK_SECRET env var, then a fixed dev key (never production)
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import time
from pathlib import Path

logger = logging.getLogger(__name__)

def _default_key_file() -> Path:
    env = os.environ.get("RUNTIME_MODELS_DIR")
    if env:
        return Path(env).parent / "link_secret.key"
    docker_data = Path("/app/data")
    if docker_data.is_dir() or os.access("/app", os.W_OK):
        return docker_data / "link_secret.key"
    return Path(__file__).resolve().parents[2] / "data" / "link_secret.key"


_KEY_FILE = _default_key_file()
_ENV_SECRET = os.environ.get("DRIVER_LINK_SECRET", "")
_TTL_HOURS = int(os.environ.get("DRIVER_LINK_TTL_HOURS", "6"))

_cached_key: bytes | None = None


def _load_key() -> bytes:
    global _cached_key
    if _cached_key:
        return _cached_key

    if _ENV_SECRET:
        _cached_key = _ENV_SECRET.encode()
        return _cached_key

    if _KEY_FILE.exists():
        try:
            _cached_key = bytes.fromhex(_KEY_FILE.read_text().strip())
            return _cached_key
        except Exception:
            pass

    # Generate and persist
    key = secrets.token_bytes(32)
    try:
        _KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        _KEY_FILE.write_text(key.hex())
        logger.info("Generated new driver link signing key at %s", _KEY_FILE)
    except Exception as exc:
        logger.warning("Could not persist signing key: %s — using in-memory key", exc)

    _cached_key = key
    return _cached_key


def _sign(digipin: str, exp: int, lang: str) -> str:
    key = _load_key()
    msg = f"{digipin}:{exp}:{lang}".encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def make_driver_url(base_url: str, digipin: str, lang: str, phrase: str = "") -> str:
    """Generate a signed driver link with expiry."""
    exp = int(time.time()) + _TTL_HOURS * 3600
    sig = _sign(digipin, exp, lang)
    url = f"{base_url}/d/{digipin}?l={lang}&exp={exp}&sig={sig}"
    if phrase:
        import urllib.parse
        url += f"&t={urllib.parse.quote(phrase)}"
    return url


def verify_driver_url(digipin: str, lang: str, exp: str, sig: str) -> bool:
    """Returns True if link is valid and not expired."""
    try:
        exp_int = int(exp)
    except (ValueError, TypeError):
        return False

    if time.time() > exp_int:
        return False

    expected_sig = _sign(digipin, exp_int, lang)
    return hmac.compare_digest(expected_sig, sig)
