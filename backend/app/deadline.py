"""Monotonic wall-clock budget shared by one utterance pipeline."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Deadline:
    expires_at: float
    budget_seconds: float = 8.0

    @classmethod
    def after(cls, seconds: float = 8.0) -> "Deadline":
        return cls(time.monotonic() + max(0.0, seconds), max(0.0, seconds))

    @property
    def remaining(self) -> float:
        return max(0.0, self.expires_at - time.monotonic())

    @property
    def expired(self) -> bool:
        return self.remaining <= 0.0

    def timeout_for(self, per_attempt: float = 4.0) -> float:
        remaining = self.remaining
        if remaining <= 0.0:
            raise asyncio.TimeoutError("utterance deadline expired")
        return min(max(0.001, per_attempt), remaining)
