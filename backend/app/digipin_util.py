"""
Pata Bolo – DIGIPIN encode/decode utilities.
Uses digipinpy (official implementation by India Post).
Module name on PyPI is 'digipinpy' but imports as 'digipin'.
"""
from __future__ import annotations

import digipin as _dp


def encode_digipin(lat: float, lng: float) -> str:
    """Encode lat/lng to a DIGIPIN string."""
    return _dp.encode(lat, lng)


def decode_digipin(code: str) -> tuple[float, float]:
    """Decode a DIGIPIN (raw or 3-3-4 formatted) to (lat, lng) center."""
    clean = code.replace("-", "").replace(" ", "").strip().upper()
    lat, lng = _dp.decode(clean)
    return lat, lng


def format_digipin(digipin: str) -> str:
    """Format DIGIPIN as 3-3-4 groups, e.g. '39J-8R2-S77Q'."""
    d = digipin.replace("-", "").replace(" ", "")
    if len(d) == 10:
        return f"{d[:3]}-{d[3:6]}-{d[6:]}"
    return digipin
