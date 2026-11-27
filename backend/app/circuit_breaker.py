"""
Circuit breaker for upstream services (Overpass, Nominatim, OSRM).

After 3 consecutive failures, skips the upstream for 60 s.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Dict

logger = logging.getLogger(__name__)

FAILURE_THRESHOLD = 3
RECOVERY_TIMEOUT = 60.0  # seconds


@dataclass
class BreakerState:
    failures: int = 0
    open_until: float = 0.0
    name: str = ""

    def is_open(self) -> bool:
        if self.open_until and time.monotonic() < self.open_until:
            return True
        return False

    def record_success(self) -> None:
        self.failures = 0
        self.open_until = 0.0

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= FAILURE_THRESHOLD:
            self.open_until = time.monotonic() + RECOVERY_TIMEOUT
            logger.warning(
                "Circuit breaker OPEN for %s — skipping for %.0fs",
                self.name, RECOVERY_TIMEOUT,
            )


_breakers: Dict[str, BreakerState] = {}


def get_breaker(name: str) -> BreakerState:
    if name not in _breakers:
        _breakers[name] = BreakerState(name=name)
    return _breakers[name]


def all_breaker_states() -> dict:
    return {name: {"open": b.is_open(), "failures": b.failures} for name, b in _breakers.items()}
