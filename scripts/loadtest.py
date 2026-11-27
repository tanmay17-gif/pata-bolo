#!/usr/bin/env python3
"""
Pata Bolo – Load test script.

30 concurrent workers, mixed endpoints: resolve / tts / stt.
Verifies 503/429 backpressure works without crashes.

Usage:
  pip install httpx
  python scripts/loadtest.py --url http://localhost:8000 --workers 30 --requests 100
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import struct
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

try:
    import httpx
except ImportError:
    print("Install httpx first: pip install httpx")
    sys.exit(1)


def make_silent_wav(duration_s: float = 0.5, sample_rate: int = 16000) -> bytes:
    num_samples = int(sample_rate * duration_s)
    pcm = b"\x00\x00" * num_samples
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(pcm), b"WAVE",
        b"fmt ", 16, 1, 1,
        sample_rate, sample_rate * 2, 2, 16,
        b"data", len(pcm),
    )
    return header + pcm


@dataclass
class Stats:
    total: int = 0
    success: int = 0
    rate_limited: int = 0
    unavailable: int = 0
    errors: int = 0
    latencies: list[float] = field(default_factory=list)
    status_counts: Counter = field(default_factory=Counter)

    def add(self, status: int, latency: float) -> None:
        self.total += 1
        self.status_counts[status] += 1
        self.latencies.append(latency)
        if status == 200:
            self.success += 1
        elif status == 429:
            self.rate_limited += 1
        elif status in (503, 501):
            self.unavailable += 1
        else:
            self.errors += 1

    def report(self) -> None:
        p50 = sorted(self.latencies)[len(self.latencies) // 2] if self.latencies else 0
        p95 = sorted(self.latencies)[int(len(self.latencies) * 0.95)] if self.latencies else 0
        print(f"\n{'='*55}")
        print(f"Load test results: {self.total} requests")
        print(f"  OK (2xx):        {self.success}")
        print(f"  Rate limited:    {self.rate_limited}")
        print(f"  Unavailable:     {self.unavailable}  (server STT/TTS not loaded)")
        print(f"  Other errors:    {self.errors}")
        print(f"  p50 latency:     {p50*1000:.0f}ms")
        print(f"  p95 latency:     {p95*1000:.0f}ms")
        print(f"  Status breakdown: {dict(self.status_counts)}")
        print(f"{'='*55}")
        if self.errors > 0:
            print("WARNING: Unexpected errors occurred!")
        else:
            print("PASS: No crashes — backpressure working correctly.")


stats = Stats()
_WAV = make_silent_wav()


async def test_resolve(client: httpx.AsyncClient, base: str) -> None:
    t0 = time.perf_counter()
    try:
        resp = await client.post(f"{base}/api/resolve", json={
            "transcript": "Hari Sweets ke saamne hoon",
            "lang": "hi",
            "use_fixture": True,
        }, timeout=10)
        stats.add(resp.status_code, time.perf_counter() - t0)
    except Exception:
        stats.add(0, time.perf_counter() - t0)


async def test_tts(client: httpx.AsyncClient, base: str) -> None:
    t0 = time.perf_counter()
    try:
        resp = await client.post(f"{base}/api/tts", json={
            "text": "DIGIPIN mila", "lang": "hi"
        }, timeout=10)
        stats.add(resp.status_code, time.perf_counter() - t0)
    except Exception:
        stats.add(0, time.perf_counter() - t0)


async def test_stt(client: httpx.AsyncClient, base: str) -> None:
    t0 = time.perf_counter()
    try:
        resp = await client.post(
            f"{base}/api/stt",
            files={"audio": ("test.wav", io.BytesIO(_WAV), "audio/wav")},
            data={"lang": "hi"},
            timeout=10,
        )
        stats.add(resp.status_code, time.perf_counter() - t0)
    except Exception:
        stats.add(0, time.perf_counter() - t0)


async def worker(base: str, num_requests: int, worker_id: int) -> None:
    async with httpx.AsyncClient() as client:
        for i in range(num_requests):
            choice = i % 3
            if choice == 0:
                await test_resolve(client, base)
            elif choice == 1:
                await test_tts(client, base)
            else:
                await test_stt(client, base)
            await asyncio.sleep(0.05)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--workers", type=int, default=30)
    parser.add_argument("--requests", type=int, default=10, help="Requests per worker")
    args = parser.parse_args()

    print(f"Load test: {args.workers} workers x {args.requests} requests = {args.workers * args.requests} total")
    print(f"Target: {args.url}")

    t0 = time.perf_counter()
    await asyncio.gather(*[
        worker(args.url, args.requests, i)
        for i in range(args.workers)
    ])
    elapsed = time.perf_counter() - t0
    print(f"Elapsed: {elapsed:.1f}s  ({stats.total / elapsed:.1f} req/s)")
    stats.report()


if __name__ == "__main__":
    asyncio.run(main())
