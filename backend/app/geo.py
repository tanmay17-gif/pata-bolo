"""
Pata Bolo – Geospatial helpers.
Road-relative geometry: given a landmark and nearby road segments,
compute constraint hypotheses for each relation type.
"""
from __future__ import annotations

import math
from typing import Optional

_R = 6_371_000.0


def haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return 2 * _R * math.asin(math.sqrt(min(1.0, a)))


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


def _nearest_point_on_segment(
    px: float, py: float,
    ax: float, ay: float,
    bx: float, by: float,
) -> tuple[float, float]:
    """Project point (px, py) onto segment (ax, ay)-(bx, by) in local planar coords."""
    dx = bx - ax
    dy = by - ay
    denom = dx * dx + dy * dy
    if denom == 0:
        return ax, ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return ax + t * dx, ay + t * dy


def nearest_road_point(
    lm_lat: float,
    lm_lng: float,
    road_nodes: list[tuple[float, float]],
) -> Optional[tuple[float, float]]:
    """Return the road node closest to the landmark."""
    if not road_nodes:
        return None
    return min(road_nodes, key=lambda n: haversine(lm_lat, lm_lng, n[0], n[1]))


def nearest_road_from_ways(
    lm_lat: float,
    lm_lng: float,
    road_ways: list[dict],
) -> tuple[Optional[tuple[float, float]], Optional[str]]:
    """
    Find the closest point on any road segment and that road's name (if any).
    Returns ((lat, lng), road_name).
    """
    best_pt: Optional[tuple[float, float]] = None
    best_name: Optional[str] = None
    best_dist = float("inf")

    for way in road_ways:
        geom = way.get("geometry", [])
        name = way.get("tags", {}).get("name")
        if len(geom) == 1:
            pt = (geom[0]["lat"], geom[0]["lon"])
            d = haversine(lm_lat, lm_lng, pt[0], pt[1])
            if d < best_dist:
                best_dist = d
                best_pt = pt
                best_name = name
            continue
        for i in range(len(geom) - 1):
            a = geom[i]
            b = geom[i + 1]
            proj_lat, proj_lng = _nearest_point_on_segment(
                lm_lat, lm_lng, a["lat"], a["lon"], b["lat"], b["lon"]
            )
            d = haversine(lm_lat, lm_lng, proj_lat, proj_lng)
            if d < best_dist:
                best_dist = d
                best_pt = (proj_lat, proj_lng)
                best_name = name

    return best_pt, best_name


def constraint_point(
    lm_lat: float,
    lm_lng: float,
    road_lat: float,
    road_lng: float,
    relation: str,
) -> tuple[float, float]:
    """Compute a single constraint point for a landmark given its relation to the road."""
    dist_to_road = haversine(lm_lat, lm_lng, road_lat, road_lng)
    bear = bearing(lm_lat, lm_lng, road_lat, road_lng) if dist_to_road > 0.5 else 0.0

    offsets = {
        "front": 15.0,
        "front_or_opposite": 15.0,
        "opposite": 35.0,
        "behind": -20.0,
        "near": 0.0,
        "above": 0.0,
        "below": 0.0,
        "inside": 0.0,
        "after": 25.0,
    }
    dist = offsets.get(relation, 0.0)
    if dist == 0.0 or dist_to_road <= 0.5:
        return lm_lat, lm_lng
    if dist < 0:
        bear = (bear + 180) % 360
        dist = abs(dist)
    return destination(lm_lat, lm_lng, bear, dist)


def constraint_hypotheses(
    lm_lat: float,
    lm_lng: float,
    road_pt: Optional[tuple[float, float]],
    relation: str,
) -> list[dict]:
    """
    Generate 1 or 2 constraint hypotheses for a landmark.
    `front_or_opposite` expands into two hypotheses: front (+15m) and opposite (+35m).
    Returns list of {"lat": float, "lng": float, "kind": str, "sigma": float}.
    """
    if road_pt is None:
        return [{"lat": lm_lat, "lng": lm_lng, "kind": relation, "sigma": 40.0}]

    r_lat, r_lng = road_pt
    if relation == "front_or_opposite":
        p_front = constraint_point(lm_lat, lm_lng, r_lat, r_lng, "front")
        p_opp = constraint_point(lm_lat, lm_lng, r_lat, r_lng, "opposite")
        return [
            {"lat": p_front[0], "lng": p_front[1], "kind": "front", "sigma": 20.0},
            {"lat": p_opp[0], "lng": p_opp[1], "kind": "opposite", "sigma": 20.0},
        ]

    sigma_map = {
        "opposite": 25.0,
        "behind": 25.0,
        "near": 40.0,
        "after": 30.0,
        "above": 20.0,
        "below": 20.0,
        "inside": 20.0,
    }
    pt = constraint_point(lm_lat, lm_lng, r_lat, r_lng, relation)
    return [{"lat": pt[0], "lng": pt[1], "kind": relation, "sigma": sigma_map.get(relation, 30.0)}]


def weighted_mean_point(
    points: list[tuple[float, float]],
    weights: list[float],
) -> tuple[float, float]:
    """Weighted mean of lat/lng points."""
    if not points:
        return 0.0, 0.0
    total_w = sum(weights)
    if total_w <= 0:
        total_w = float(len(points))
        weights = [1.0] * len(points)
    lat = sum(p[0] * w for p, w in zip(points, weights)) / total_w
    lng = sum(p[1] * w for p, w in zip(points, weights)) / total_w
    return lat, lng


def compute_residual(
    pin: tuple[float, float],
    constraint_points: list[tuple[float, float]],
    weights: list[float],
) -> float:
    """Weighted mean squared distance from pin to constraint points (metres^2)."""
    if not constraint_points:
        return 0.0
    total_w = sum(weights)
    if total_w <= 0:
        return 0.0
    return sum(
        w * haversine(pin[0], pin[1], cp[0], cp[1]) ** 2
        for cp, w in zip(constraint_points, weights)
    ) / total_w
