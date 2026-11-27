"""
Lightweight in-memory metrics collector for Pata Bolo.
Exposed at GET /api/admin/metrics when ADMIN_TOKEN is configured.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Deque


class MetricsCollector:
    def __init__(self) -> None:
        self.request_counts: dict[str, int] = defaultdict(int)
        self.status_counts: dict[int, int] = defaultdict(int)
        self.latencies_ms: Deque[float] = deque(maxlen=1000)
        self.cache_hits: dict[str, int] = defaultdict(int)
        self.cache_misses: dict[str, int] = defaultdict(int)
        self.upstream_failures: dict[str, int] = defaultdict(int)
        self.stt_latencies_ms: Deque[float] = deque(maxlen=200)
        self.tts_latencies_ms: Deque[float] = deque(maxlen=200)
        self.started_at = time.time()

    def record_request(self, path: str, status: int, dur_ms: float) -> None:
        self.request_counts[path] += 1
        self.status_counts[status] += 1
        self.latencies_ms.append(dur_ms)

    def record_cache(self, name: str, hit: bool) -> None:
        if hit:
            self.cache_hits[name] += 1
        else:
            self.cache_misses[name] += 1

    def record_upstream_failure(self, service: str) -> None:
        self.upstream_failures[service] += 1

    def record_stt_latency(self, ms: float) -> None:
        self.stt_latencies_ms.append(ms)

    def record_tts_latency(self, ms: float) -> None:
        self.tts_latencies_ms.append(ms)

    @staticmethod
    def _percentiles(values: Deque[float]) -> dict[str, float]:
        if not values:
            return {"p50": 0.0, "p95": 0.0}
        s = sorted(values)
        n = len(s)
        return {
            "p50": round(s[n // 2], 1),
            "p95": round(s[min(n - 1, int(n * 0.95))], 1),
        }

    def snapshot(self) -> dict:
        cache_ratios = {}
        for k in set(self.cache_hits) | set(self.cache_misses):
            h = self.cache_hits[k]
            m = self.cache_misses[k]
            cache_ratios[k] = {
                "hits": h,
                "misses": m,
                "hit_ratio": round(h / (h + m), 3) if (h + m) > 0 else 0.0,
            }
        return {
            "uptime_s": int(time.time() - self.started_at),
            "requests": dict(self.request_counts),
            "statuses": {str(k): v for k, v in self.status_counts.items()},
            "latency_ms": self._percentiles(self.latencies_ms),
            "stt_latency_ms": self._percentiles(self.stt_latencies_ms),
            "tts_latency_ms": self._percentiles(self.tts_latencies_ms),
            "cache": cache_ratios,
            "upstream_failures": dict(self.upstream_failures),
        }


metrics = MetricsCollector()
