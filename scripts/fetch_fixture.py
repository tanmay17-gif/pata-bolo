#!/usr/bin/env python3
"""
Fetch demo Overpass fixture for a neighbourhood.
Usage: python scripts/fetch_fixture.py [lat] [lng] [radius]
Default: Mumbai (19.0760, 72.8777), radius 1500m
"""
import asyncio
import json
import sys
from pathlib import Path

import httpx

MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

OUTPUT = Path(__file__).parent.parent / "backend" / "fixtures" / "demo_overpass.json"


async def fetch(lat: float, lng: float, radius: int) -> dict:
    query = f"""
[out:json][timeout:30];
(
  nwr["name"](around:{radius},{lat},{lng});
  way["highway"](around:{radius},{lat},{lng});
);
out center tags 400;
"""
    for mirror in MIRRORS:
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(mirror, data={"data": query})
                resp.raise_for_status()
                return resp.json()
        except Exception as e:
            print(f"Mirror {mirror} failed: {e}")
    raise RuntimeError("All mirrors failed")


async def main():
    lat = float(sys.argv[1]) if len(sys.argv) > 1 else 19.0760
    lng = float(sys.argv[2]) if len(sys.argv) > 2 else 72.8777
    radius = int(sys.argv[3]) if len(sys.argv) > 3 else 1500

    print(f"Fetching Overpass data for ({lat}, {lng}), radius={radius}m...")
    data = await fetch(lat, lng, radius)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Saved {len(data.get('elements', []))} elements to {OUTPUT}")


if __name__ == "__main__":
    asyncio.run(main())
