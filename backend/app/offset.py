"""
Place an unmapped landmark relative to where the customer is standing.

The stored point always comes from the customer's own GPS plus an offset. Which way
"front" points is taken from the nearest road (people face it), else the phone heading;
with neither, no direction is invented.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from backend.app.geo import bearing, destination, haversine, nearest_road_from_ways

# Degrees to add to the way the customer is facing (0 = north, clockwise).
_TURN = {"front": 0.0, "right": 90.0, "behind": 180.0, "left": 270.0}


@dataclass
class Estimate:
    lat: float
    lng: float
    sigma_m: float
    method: str  # "road" | "compass" | "at_customer"


def estimate_landmark(
    lat: float, lng: float, roads: list, direction: Optional[str] = None,
    distance_m: Optional[float] = None, heading_deg: Optional[float] = None,
) -> Estimate:
    facing: Optional[float] = None
    method, sigma, default_m = "at_customer", 15.0, 15.0
    road_pt, _ = nearest_road_from_ways(lat, lng, roads)
    road_m = haversine(lat, lng, road_pt[0], road_pt[1]) if road_pt else None
    if road_m is not None and 3.0 <= road_m <= 40.0:
        facing, method = bearing(lat, lng, road_pt[0], road_pt[1]), "road"
        if direction == "front":  # across the road
            default_m = min(35.0, max(12.0, 2.0 * road_m))
    elif heading_deg is not None:
        facing, method, sigma = float(heading_deg), "compass", 20.0
    if direction not in _TURN or facing is None:
        return Estimate(lat, lng, max(15.0, float(distance_m or 15.0)), "at_customer")
    point = destination(lat, lng, (facing + _TURN[direction]) % 360.0, float(distance_m or default_m))
    return Estimate(*point, sigma, method)
