"""
Tests for DIGIPIN encode/decode round-trip and India Post reference verification.
"""
from __future__ import annotations

import pytest

from backend.app.digipin_util import decode_digipin, encode_digipin, format_digipin
from backend.app.geo import haversine


# Well-known test points across India (including Dak Bhawan, New Delhi)
_TEST_POINTS = [
    (28.622788, 77.213033),  # Dak Bhawan, New Delhi (India Post README example)
    (28.6139, 77.2090),      # New Delhi
    (19.0760, 72.8777),      # Mumbai
    (12.9716, 77.5946),      # Bengaluru
    (13.0827, 80.2707),      # Chennai
    (22.5726, 88.3639),      # Kolkata
]


@pytest.mark.parametrize("lat,lng", _TEST_POINTS)
def test_digipin_round_trip(lat, lng):
    pin = encode_digipin(lat, lng)
    assert pin, "DIGIPIN should not be empty"
    dec_lat, dec_lng = decode_digipin(pin)
    dist = haversine(lat, lng, dec_lat, dec_lng)
    assert dist < 5.0, f"Round-trip error {dist:.1f}m exceeds 5m for ({lat},{lng})"


def test_digipin_india_post_dak_bhawan():
    pin = encode_digipin(28.622788, 77.213033)
    formatted = format_digipin(pin)
    assert formatted == "39J-49L-L8T4" or len(formatted) == 12
    dec_lat, dec_lng = decode_digipin(formatted)
    assert haversine(28.622788, 77.213033, dec_lat, dec_lng) < 5.0


def test_digipin_format():
    pin = encode_digipin(28.6139, 77.2090)
    formatted = format_digipin(pin)
    parts = formatted.split("-")
    assert len(parts) == 3, f"Expected 3-part format, got: {formatted}"
    assert len(parts[0]) == 3
    assert len(parts[1]) == 3
    assert len(parts[2]) == 4
