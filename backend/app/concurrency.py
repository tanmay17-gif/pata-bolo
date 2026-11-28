"""
Bounded concurrency helpers for CPU-heavy inference (STT/TTS) and upstream HTTP calls.

- STT semaphore: 2 concurrent decodes, 3 s queue wait -> 503 + Retry-After
- TTS semaphore: 2 concurrent syntheses, 3 s queue wait -> 503 + Retry-After
- Outbound upstream semaphore: 2 concurrent HTTP calls
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator


class QueueTimeoutError(Exception):
    """Raised when waiting for a semaphore exceeds queue_timeout."""


stt_semaphore = asyncio.Semaphore(2)
tts_semaphore = asyncio.Semaphore(2)
upstream_semaphore = asyncio.Semaphore(2)
overpass_semaphore = asyncio.Semaphore(6)


@asynccontextmanager
async def acquire_with_timeout(
    sem: asyncio.Semaphore, timeout_s: float = 3.0
) -> AsyncIterator[None]:
    """Acquire an asyncio.Semaphore within timeout_s or raise QueueTimeoutError."""
    try:
        await asyncio.wait_for(sem.acquire(), timeout=timeout_s)
    except asyncio.TimeoutError as exc:
        raise QueueTimeoutError("Service busy, please retry") from exc
    try:
        yield
    finally:
        sem.release()
