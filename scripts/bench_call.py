#!/usr/bin/env python3
"""End-to-end call-path benchmark: accuracy and latency of customer location turns.

Unlike scripts/eval_resolver.py (which calls the resolver directly with the
geocoders switched off), this drives the real HTTP endpoints
(POST /api/call, POST /api/call/{id}/utterance) through the full stack:
intent classifier, parser, resolver, Overpass/Photon/Nominatim clients with
their semaphores, throttles, caches and deadlines, and driver guidance.

Only the network is simulated. Upstream responses come from the checked-in live
OSM snapshots in backend/tests/fixtures/resolver_eval, served through an
httpx.MockTransport with realistic per-service latency.

Scenarios per case (20 cases x 5 scenarios = 100 turns):
  clean      transcript as written, phone GPS 150 m away, acc 30 m
  noisy      STT-style: lowercase, no punctuation, one-letter misspelling
  decoy      same-name branch 1.8 km away plus poor GPS (400 m off, acc 400 m)
  coarse     desktop/IP-grade fix: 700 m off, acc 1500 m
  no_gps     no GPS at all; only a spoken locality ("<locality> mein" / "in <locality>")

Run:  .venv/bin/python scripts/bench_call.py [--json out.json] [--latency-scale 1.0]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FIXTURE_DIR = ROOT / "backend" / "tests" / "fixtures" / "resolver_eval"

# Typical public-server latencies from India (ms). Scaled by --latency-scale.
LATENCY_MS = {"overpass": 900, "photon": 350, "nominatim": 450, "osrm": 300}
SUCCESS_M = 40.0


def _destination(lat: float, lng: float, bearing: float, dist_m: float) -> tuple[float, float]:
    from backend.app.geo import destination
    return destination(lat, lng, bearing, dist_m)


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    from backend.app.geo import haversine
    return haversine(a[0], a[1], b[0], b[1])


def _misspell(name: str) -> str:
    """One realistic STT error: swap a vowel in the longest word."""
    words = name.split()
    if not words:
        return name
    idx = max(range(len(words)), key=lambda i: len(words[i]))
    word = words[idx]
    swaps = {"a": "e", "e": "i", "i": "ee", "o": "u", "u": "oo"}
    for pos in range(1, len(word)):
        ch = word[pos].lower()
        if ch in swaps:
            word = word[:pos] + swaps[ch] + word[pos + 1:]
            break
    words[idx] = word
    return " ".join(words)


def _noisy(transcript: str, name: str) -> str:
    text = transcript.replace(name, _misspell(name))
    text = "".join(ch for ch in text if ch.isalnum() or ch.isspace() or ord(ch) > 127)
    return text.lower()


def _point(obj: dict) -> tuple[float, float] | None:
    if "lat" in obj and "lon" in obj:
        return float(obj["lat"]), float(obj["lon"])
    center = obj.get("center") or {}
    if "lat" in center:
        return float(center["lat"]), float(center["lon"])
    coords = (obj.get("geometry") or {}).get("coordinates") or []
    if len(coords) >= 2:
        return float(coords[1]), float(coords[0])
    return None


def _locality(snapshot: dict[str, Any], truth: tuple[float, float], fallback: str) -> str:
    for feature in snapshot.get("features", []):
        point = _point(feature)
        if point and _distance(point, truth) < 1:
            props = feature.get("properties", {})
            return props.get("locality") or props.get("district") or props.get("city") or fallback
    return fallback


def _with_area(transcript: str, lang: str, locality: str) -> str:
    if lang == "en":
        return f"{transcript} in {locality}"
    return f"{locality} mein, {transcript}"


def _decoy(elements: list[dict], features: list[dict], truth: tuple[float, float], gps_bearing: float) -> tuple[list, list]:
    """Clone the true place 1.8 km away, opposite the GPS offset (chains have many branches)."""
    dlat, dlng = _destination(truth[0], truth[1], (gps_bearing + 180) % 360, 1800)
    new_elements, new_features = list(elements), list(features)
    for elem in elements:
        point = _point(elem)
        if point and _distance(point, truth) < 1:
            clone = json.loads(json.dumps(elem))
            clone["id"] = int(clone.get("id") or 0) + 9_000_000_000
            clone.pop("center", None)
            clone.update({"type": "node", "lat": dlat, "lon": dlng})
            new_elements.append(clone)
    for feature in features:
        point = _point(feature)
        if point and _distance(point, truth) < 1:
            clone = json.loads(json.dumps(feature))
            clone["geometry"]["coordinates"] = [dlng, dlat]
            clone["properties"]["osm_id"] = int(clone["properties"].get("osm_id") or 0) + 9_000_000_000
            new_features.append(clone)
    return new_elements, new_features


class Upstream:
    """Simulated OSM-family services backed by one case's snapshot."""

    def __init__(self, scale: float) -> None:
        self.scale = scale
        self.elements: list[dict] = []
        self.features: list[dict] = []
        self.area_point: tuple[float, float] | None = None
        self.calls: dict[str, int] = {}

    def load(self, elements: list[dict], features: list[dict], area_point: tuple[float, float] | None) -> None:
        self.elements, self.features, self.area_point = elements, features, area_point
        self.calls = {}

    async def handle(self, request):
        import httpx
        host = urlsplit(str(request.url)).netloc
        service = (
            "overpass" if "overpass" in host else
            "photon" if "photon" in host else
            "nominatim" if "nominatim" in host else
            "osrm" if ("osrm" in host or "router" in host) else "other"
        )
        self.calls[service] = self.calls.get(service, 0) + 1
        await asyncio.sleep(LATENCY_MS.get(service, 200) * self.scale / 1000.0)
        if service == "overpass":
            return httpx.Response(200, json={"elements": self.elements}, request=request)
        if service == "photon":
            return httpx.Response(200, json={"features": self.features}, request=request)
        if service == "nominatim":
            query = parse_qs(urlsplit(str(request.url)).query)
            q = (query.get("q") or [""])[0]
            items: list[dict] = []
            if "viewbox" not in query:  # area geocode
                if self.area_point:
                    items.append({"lat": str(self.area_point[0]), "lon": str(self.area_point[1]),
                                  "name": q, "display_name": q, "class": "place", "type": "suburb"})
            else:
                for feature in self.features:
                    props = feature.get("properties", {})
                    point = _point(feature)
                    if not point or not props.get("name"):
                        continue
                    items.append({
                        "lat": str(point[0]), "lon": str(point[1]), "name": props["name"],
                        "class": props.get("osm_key", ""), "type": props.get("osm_value", ""),
                        "address": {"road": props.get("street", "")}, "extratags": {},
                    })
            return httpx.Response(200, json=items, request=request)
        if service == "osrm":
            return httpx.Response(503, json={"code": "Unavailable"}, request=request)
        return httpx.Response(404, request=request)


def _reset_state() -> None:
    from backend.app import overpass, neighborhood, call_state
    from backend.app.middleware import rate_limit
    for module in (overpass, neighborhood):
        for name, value in vars(module).items():
            if name.startswith("_") and isinstance(value, dict) and ("cache" in name or "tile" in name or "prefetch" in name):
                value.clear()
    rate_limit._rate_data.clear()
    rate_limit._buckets.clear()
    calls = getattr(call_state, "_calls", None)
    if isinstance(calls, dict):
        calls.clear()


async def run(scale: float, only: set[str] | None) -> dict[str, Any]:
    import httpx
    tmp = tempfile.mkdtemp(prefix="patabolo-bench-")
    from backend.app.config import settings
    settings.db_path = os.path.join(tmp, "bench.db")
    settings.demo_fixture = ""
    for key_name in ("gemini_api_key", "openrouter_api_key"):
        if hasattr(settings, key_name):
            setattr(settings, key_name, "")
    from backend.app.main import app

    real_client = httpx.AsyncClient
    api = real_client(transport=httpx.ASGITransport(app=app), base_url="http://bench")
    upstream = Upstream(scale)

    def build_client(*args, **kwargs):
        kwargs.pop("transport", None)
        return real_client(*args, transport=httpx.MockTransport(upstream.handle), **kwargs)

    httpx.AsyncClient = build_client  # type: ignore[assignment]

    cases = json.loads((FIXTURE_DIR / "cases.json").read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    try:
        for case in cases:
            snapshot = json.loads((FIXTURE_DIR / case["snapshot"]).read_text(encoding="utf-8"))
            truth = (case["true_location"]["lat"], case["true_location"]["lng"])
            locality = _locality(snapshot, truth, case["area"].split()[0])
            scenarios = {
                "clean": dict(text=case["transcript"], gps=(150, 0, 30), decoy=False),
                "noisy": dict(text=_noisy(case["transcript"], case["landmark_name"]), gps=(150, 90, 30), decoy=False),
                "decoy": dict(text=case["transcript"], gps=(400, 45, 400), decoy=True),
                "coarse": dict(text=case["transcript"], gps=(700, 200, 1500), decoy=False),
                "no_gps": dict(text=_with_area(case["transcript"], case["language"], locality), gps=None, decoy=False),
            }
            for scenario, spec in scenarios.items():
                if only and scenario not in only:
                    continue
                _reset_state()
                settings.db_path = os.path.join(tmp, f"{case['id']}-{scenario}.db")
                elements, features = snapshot["elements"], snapshot["features"]
                gps_payload = None
                if spec["gps"]:
                    dist, bearing, acc = spec["gps"]
                    glat, glng = _destination(truth[0], truth[1], bearing, dist)
                    gps_payload = {"lat": glat, "lng": glng, "acc": acc}
                    if spec["decoy"]:
                        elements, features = _decoy(elements, features, truth, bearing)
                upstream.load(elements, features, _destination(truth[0], truth[1], 300, 700))

                create = await api.post("/api/call", json={
                    "customer_lang": case["language"], "driver_lang": "hi",
                    **({"gps": gps_payload} if gps_payload else {}),
                })
                call_id = create.json()["call_id"]
                await api.post(f"/api/call/{call_id}/utterance", json={
                    "speaker": "driver", "text": "kahan ho aap?", "lang": "hi",
                })
                customer_turn = {
                    "speaker": "customer", "text": spec["text"], "lang": case["language"],
                    **({"gps": gps_payload} if gps_payload else {}),
                }
                started = time.perf_counter()
                resp = await api.post(f"/api/call/{call_id}/utterance", json=customer_turn)
                cold_ms = (time.perf_counter() - started) * 1000
                body = resp.json() if resp.status_code == 200 else {"status": f"http_{resp.status_code}"}
                pin = body.get("pin")
                error_m = _distance(truth, (pin["lat"], pin["lng"])) if pin else None
                calls_cold = dict(upstream.calls)

                started = time.perf_counter()
                await api.post(f"/api/call/{call_id}/utterance", json=customer_turn)
                warm_ms = (time.perf_counter() - started) * 1000

                rows.append({
                    "case": case["id"], "lang": case["language"], "scenario": scenario,
                    "text": spec["text"], "status": body.get("status"), "intent": body.get("intent"),
                    "error_m": None if error_m is None else round(error_m, 1),
                    "ok": error_m is not None and error_m <= SUCCESS_M,
                    "confidence": body.get("confidence"),
                    "cold_ms": round(cold_ms, 1), "warm_ms": round(warm_ms, 1),
                    "upstream_calls": calls_cold,
                })
    finally:
        httpx.AsyncClient = real_client  # type: ignore[assignment]
        await api.aclose()

    def pct(values: list[float], p: float) -> float | None:
        if not values:
            return None
        values = sorted(values)
        return round(values[min(len(values) - 1, int(round(p * (len(values) - 1))))], 1)

    summary: dict[str, Any] = {}
    for scenario in ("clean", "noisy", "decoy", "coarse", "no_gps"):
        sub = [r for r in rows if r["scenario"] == scenario]
        if not sub:
            continue
        errs = [r["error_m"] for r in sub if r["error_m"] is not None]
        summary[scenario] = {
            "n": len(sub),
            "within_40m": sum(r["ok"] for r in sub),
            "acc_rate": round(sum(r["ok"] for r in sub) / len(sub), 3),
            "no_pin": sum(r["error_m"] is None for r in sub),
            "median_err_m": round(statistics.median(errs), 1) if errs else None,
            "cold_p50_ms": pct([r["cold_ms"] for r in sub], 0.5),
            "cold_p95_ms": pct([r["cold_ms"] for r in sub], 0.95),
            "warm_p50_ms": pct([r["warm_ms"] for r in sub], 0.5),
            "avg_upstream_calls": round(statistics.mean(sum(r["upstream_calls"].values()) for r in sub), 1),
        }
    total_ok = sum(r["ok"] for r in rows)
    summary["overall"] = {
        "n": len(rows), "within_40m": total_ok,
        "acc_rate": round(total_ok / len(rows), 3) if rows else 0.0,
        "no_pin": sum(r["error_m"] is None for r in rows),
        "median_err_m": None,
        "cold_p50_ms": pct([r["cold_ms"] for r in rows], 0.5),
        "cold_p95_ms": pct([r["cold_ms"] for r in rows], 0.95),
        "warm_p50_ms": pct([r["warm_ms"] for r in rows], 0.5),
        "avg_upstream_calls": round(statistics.mean(sum(r["upstream_calls"].values()) for r in rows), 1) if rows else 0,
    }
    return {"latency_ms": {k: v * scale for k, v in LATENCY_MS.items()}, "summary": summary, "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", help="write full results to this path")
    parser.add_argument("--latency-scale", type=float, default=1.0)
    parser.add_argument("--only", help="comma-separated scenarios")
    args = parser.parse_args()
    only = set(args.only.split(",")) if args.only else None
    result = asyncio.run(run(args.latency_scale, only))
    print(f"{'scenario':8} {'acc':>6} {'no_pin':>6} {'med_m':>7} {'cold50':>7} {'cold95':>7} {'warm50':>7} {'calls':>5}")
    for name, s in result["summary"].items():
        print(f"{name:8} {s['acc_rate']:>6.0%} {s['no_pin']:>6} {str(s['median_err_m']):>7} "
              f"{s['cold_p50_ms']:>7} {s['cold_p95_ms']:>7} {s['warm_p50_ms']:>7} {s['avg_upstream_calls']:>5}")
    if args.json:
        Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
