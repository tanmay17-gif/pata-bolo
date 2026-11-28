"""Deterministic replay of the checked-in live OSM resolver evaluation set."""
from __future__ import annotations

from collections import Counter

import pytest

from scripts.eval_resolver import FIXTURE_DIR, _load_copies, _run_case_samples


@pytest.mark.asyncio
async def test_live_osm_resolver_eval_stays_within_30m():
    cases, snapshots = _load_copies()
    assert len(cases) == 20
    assert len({case["area_id"] for case in cases}) >= 3
    assert Counter(case["language"] for case in cases) == {"hi": 5, "en": 5, "mr": 5, "ta": 5}
    assert all(snapshot["source"] == "photon_live_osm" for snapshot in snapshots.values())
    assert all((FIXTURE_DIR / case["snapshot"]).is_file() for case in cases)

    metrics = await _run_case_samples(cases, snapshots)

    assert metrics["samples"] == 80
    assert metrics["success_rate"] >= 0.90
    assert metrics["median_error_m"] <= 30
    assert metrics["p95_error_m"] <= 30
    assert metrics["failures"] == []
