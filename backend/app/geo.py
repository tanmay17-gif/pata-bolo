"""
Pata Bolo – Geospatial helpers.
Road-relative geometry: given a landmark and nearby road,
compute constraint points for each relation type.
"""
from __future__ import annotations

import math
from typing import Optional


# Earth radius in metres
_R = 6_371_000.0


def haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return 2 * _R * math.asin(math.sqrt(a))


def bearing(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return bearing in degrees (0 = north, clockwise)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dlam = math.radians(lng2 - lng1)
    x = math.sin(dlam) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlam)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def destination(lat: float, lng: float, bearing_deg: float, distance_m: float) -> tuple[float, float]:
    """Return (lat, lng) of a point `distance_m` away in `bearing_deg` direction."""
    d = distance_m / _R
    phi = math.radians(lat)
    lam = math.radians(lng)
    theta = math.radians(bearing_deg)
    phi2 = math.asin(
        math.sin(phi) * math.cos(d) + math.cos(phi) * math.sin(d) * math.cos(theta)
    )
    lam2 = lam + math.atan2(
        math.sin(theta) * math.sin(d) * math.cos(phi),
        math.cos(d) - math.sin(phi) * math.sin(phi2),
    )
    return math.degrees(phi2), math.degrees(lam2)


def nearest_road_point(
    lm_lat: float, lm_lng: float,
    road_nodes: list[tuple[float, float]],
) -> Optional[tuple[float, float]]:
    """Return the road node closest to the landmark."""
    if not road_nodes:
        return None
    best = min(road_nodes, key=lambda n: haversine(lm_lat, lm_lng, n[0], n[1]))
    return best


def constraint_point(
    lm_lat: float,
    lm_lng: float,
    road_lat: float,
    road_lng: float,
    relation: str,
) -> tuple[float, float]:
    """
    Compute the constraint point for a landmark given its relation to the road.
    road is the nearest road point; `v` is the unit vector from lm to road.
    """
    bear = bearing(lm_lat, lm_lng, road_lat, road_lng)

    offsets = {
        "front_or_opposite": 15.0,  # half-way between front and opposite
        "opposite": 35.0,
        "behind": -20.0,  # negative = away from road
        "near": 0.0,
        "above": 0.0,
        "below": 0.0,
        "inside": 0.0,
        "after": 25.0,
    }
    dist = offsets.get(relation, 0.0)
    if dist == 0.0:
        return lm_lat, lm_lng
    if dist < 0:
        # Away from road
        bear = (bear + 180) % 360
        dist = abs(dist)
    return destination(lm_lat, lm_lng, bear, dist)


def weighted_mean_point(
    points: list[tuple[float, float]],
    weights: list[float],
) -> tuple[float, float]:
    """Weighted mean of lat/lng points."""
    if not points:
        return 0.0, 0.0
    total_w = sum(weights)
    if total_w == 0:
        total_w = 1.0
    lat = sum(p[0] * w for p, w in zip(points, weights)) / total_w
    lng = sum(p[1] * w for p, w in zip(points, weights)) / total_w
    return lat, lng


def compute_residual(
    pin: tuple[float, float],
    constraint_points: list[tuple[float, float]],
    weights: list[float],
) -> float:
    """Weighted mean squared distance from pin to constraint points (metres)."""
    if not constraint_points:
        return 0.0
    total_w = sum(weights) or 1.0
    return sum(
        w * haversine(pin[0], pin[1], cp[0], cp[1]) ** 2
        for cp, w in zip(constraint_points, weights)
    ) / total_w
