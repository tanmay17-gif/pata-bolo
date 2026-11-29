"""Failure-path tests for OSM-family resolver requests and utterance deadlines."""
from __future__ import annotations

import asyncio
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from backend.app import osm_http, overpass
from backend.app.config import settings
from backend.app.deadline import Deadline
from backend.app.main import app


def _mock_httpx_client(monkeypatch, handler):
    real_client = httpx.AsyncClient

    def build_client(*args, **kwargs):
        return real_client(transport=httpx.MockTransport(handler), *args, **kwargs)

    monkeypatch.setattr(osm_http.httpx, "AsyncClient", build_client)


@pytest.mark.asyncio
async def test_osm_family_requests_share_identifying_headers_and_service_parameters(monkeypatch):
    monkeypatch.setattr(settings, "public_url", "https://pata.example")
    monkeypatch.setattr(settings, "repo_url", "")
    monkeypatch.setattr(settings, "contact_email", "resolver@example.test")
    monkeypatch.setattr(settings, "nominatim_email", "")
    requests: list[httpx.Request] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={}, request=request)

    _mock_httpx_client(monkeypatch, respond)
    await osm_http.request(
        "overpass", "POST", "https://overpass.example/api/interpreter",
        data={"data": "[out:json];"},
    )
    await osm_http.request("photon", "GET", "https://photon.example/api/", params={"q": "school"})
    await osm_http.request(
        "nominatim", "GET", "https://nominatim.example/search",
        params={"q": "school", "format": "json"},
    )

    assert len(requests) == 3
    for request in requests:
        assert request.headers["user-agent"] == (
            "PataBolo/1.0 (https://pata.example; contact: resolver@example.test)"
        )
        assert request.headers["referer"] == "https://pata.example"
        assert request.headers["accept"] == "*/*"
    overpass_request = requests[0]
    assert overpass_request.method == "POST"
    assert overpass_request.headers["content-type"].startswith("application/x-www-form-urlencoded")
    assert parse_qs(overpass_request.content.decode())["data"] == ["[out:json];"]
    nominatim_query = parse_qs(urlsplit(str(requests[2].url)).query)
    assert nominatim_query["email"] == ["resolver@example.test"]


@pytest.mark.asyncio
async def test_overpass_406_and_hung_mirrors_fall_back_to_photon(monkeypatch):
    from backend.app import overpass
    from backend.app.parser import parse_transcript
    from backend.app.resolver import resolve_location

    reject_url = "https://reject-overpass.test/api/interpreter"
    hang_urls = [
        "https://hang-one-overpass.test/api/interpreter",
        "https://hang-two-overpass.test/api/interpreter",
    ]
    monkeypatch.setattr(settings, "overpass_urls", ",".join([reject_url, *hang_urls]))
    monkeypatch.setattr(settings, "nominatim_url", "https://nominatim.test")
    monkeypatch.setattr(settings, "public_url", "https://pata.example")
    # This test intentionally fans out four geocoder calls in one fresh
    # pytest loop; avoid carrying the app-wide semaphore's loop binding.
    monkeypatch.setattr(overpass, "upstream_semaphore", asyncio.Semaphore(8))
    never = asyncio.Event()
    seen: list[httpx.Request] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        host = request.url.host
        if host == "reject-overpass.test":
            return httpx.Response(406, text="Overpass request format rejected", request=request)
        if host in {"hang-one-overpass.test", "hang-two-overpass.test"}:
            await never.wait()
        if host == "photon.komoot.io":
            return httpx.Response(200, json={"features": [{
                "geometry": {"coordinates": [77.0, 12.0]},
                "properties": {
                    "name": "Guru Nanak Khalsa College",
                    "osm_key": "amenity",
                    "osm_value": "school",
                },
            }]}, request=request)
        if host == "nominatim.test":
            return httpx.Response(200, json=[], request=request)
        raise AssertionError(f"Unexpected mocked upstream: {request.url}")

    _mock_httpx_client(monkeypatch, respond)
    trace: list[dict] = []
    started = time.perf_counter()
    result = await resolve_location(
        parsed=parse_transcript("खालसा कॉलेज के नीचे", "hi"),
        gps={"lat": 12.0, "lng": 77.0, "acc": 20.0},
        lang="hi",
        whisper=False,
        area_hint=None,
        use_fixture=False,
        trace=trace,
        # Leave enough time for each individual 4 s upstream timeout to fire
        # and be recorded before the utterance-wide deadline cancels the race.
        deadline=Deadline.after(4.5),
    )

    assert time.perf_counter() - started < 5.5
    assert result["status"] == "ok", (
        result.get("status"),
        [(row.get("step"), row.get("detail"), row.get("data", {}).get("sources")) for row in trace],
        [(request.url.host, request.url.params.get("q")) for request in seen],
    )
    assert "photon" in result["candidate_sources"]
    http_rows = [row["data"] for row in trace if row.get("step") == "upstream_http"]
    assert any(row.get("http_status") == 406 for row in http_rows)
    assert sum(bool(row.get("timeout")) for row in http_rows) >= 2, (
        [(row.get("service"), row.get("http_status"), row.get("timeout"), row.get("error")) for row in http_rows],
        [request.url.host for request in seen],
    )
    assert all(request.headers.get("user-agent", "").startswith("PataBolo/1.0") for request in seen)
    assert any(
        request.url.host == "photon.komoot.io" and request.url.params.get("q") == "khalsa"
        for request in seen
    )


@pytest.mark.asyncio
async def test_nominatim_403_is_recorded_and_returns_no_candidates(monkeypatch):
    monkeypatch.setattr(settings, "nominatim_url", "https://blocked-nominatim.test")

    async def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="Access denied by upstream policy", request=request)

    _mock_httpx_client(monkeypatch, respond)
    trace: list[dict] = []
    candidates = await overpass.search_nominatim(
        "a transient test query", trace=trace, deadline=Deadline.after(1.0),
    )

    assert candidates == []
    row = next(row["data"] for row in trace if row.get("step") == "upstream_http")
    assert row["http_status"] == 403
    assert row["error_body"] == "Access denied by upstream policy"


def test_call_endpoint_returns_a_status_when_every_upstream_hangs(monkeypatch):
    from backend.app.call_state import _calls
    from backend.app.routes import call as call_routes
    from backend.app.overpass import _cache, _nominatim_search_cache, _photon_cache
    from backend.app.neighborhood import _memory_tiles
    from fastapi.testclient import TestClient

    monkeypatch.setattr(settings, "overpass_urls", ",".join([
        "https://hang-a-overpass.test/api/interpreter",
        "https://hang-b-overpass.test/api/interpreter",
        "https://hang-c-overpass.test/api/interpreter",
    ]))
    monkeypatch.setattr(settings, "nominatim_url", "https://hang-nominatim.test")
    monkeypatch.setattr(settings, "demo_fixture", "")
    monkeypatch.setattr(call_routes, "schedule_prefetch", lambda *_args, **_kwargs: None)
    async def no_index(_lat: float, _lng: float, **_kwargs):
        return None
    async def no_aliases(_lat: float, _lng: float, _radius: int):
        return []
    monkeypatch.setattr("backend.app.resolver.get_local_index", no_index)
    monkeypatch.setattr("backend.app.resolver.get_aliases_near", no_aliases)

    # Python 3.9 may leave the main thread without a default loop after a
    # TestClient case; Event() still binds to that loop on this version.
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())
    never = asyncio.Event()

    async def hang(_request: httpx.Request) -> httpx.Response:
        await never.wait()
        raise AssertionError("unreachable")

    _mock_httpx_client(monkeypatch, hang)
    _calls.clear()
    _cache.clear()
    _nominatim_search_cache.clear()
    _photon_cache.clear()
    _memory_tiles.clear()
    started = time.perf_counter()
    with TestClient(app) as client:
        created = client.post("/api/call", json={"customer_lang": "hi", "driver_lang": "en"})
        call_id = created.json()["call_id"]
        response = client.post(f"/api/call/{call_id}/utterance", json={
            "speaker": "customer",
            "text": "Sunrise College ke saamne hoon",
            "lang": "hi",
            "gps": {"lat": 12.0, "lng": 77.0, "acc": 500.0},
            "use_fixture": False,
        })
    elapsed = time.perf_counter() - started

    assert response.status_code == 200
    # Either it says the map is slow, or it marks the place from the caller's own fix.
    assert response.json()["status"] in {"slow_source", "no_match", "ok"}
    assert elapsed <= 9.0
