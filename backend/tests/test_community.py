"""The learning loop: an unmapped stall taught on one call resolves on the next; home pins stay private."""
from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from backend.app import community
import backend.app.resolver as resolver
from backend.app.config import settings
from backend.app.geo import destination, haversine
from backend.app.main import app

DOOR = (19.0760, 72.8777)
PHRASE = "Ramu Chaiwale ke peeche"


@pytest.fixture
def client(monkeypatch, tmp_path):
    async def nothing(*_a, **_k):
        return []

    async def no_overpass(*_a, **_k):
        return [], "live"

    async def no_index(*_a, **_k):
        return None

    monkeypatch.setattr(settings, "db_path", str(tmp_path / "test.db"))
    monkeypatch.setattr(settings, "demo_fixture", "")
    monkeypatch.setattr(resolver, "fetch_landmark_candidates", no_overpass)
    monkeypatch.setattr(resolver, "search_photon", nothing)
    monkeypatch.setattr(resolver, "search_nominatim", nothing)
    monkeypatch.setattr(resolver, "get_local_index", no_index)
    monkeypatch.setattr("backend.app.routes.call.schedule_prefetch", lambda *_a, **_k: False)
    return TestClient(app)


def _call(client, token, point=None):
    body = {"customer_lang": "hi", "driver_lang": "hi", "caller_token": token}
    if point:
        body["gps"] = {"lat": point[0], "lng": point[1], "acc": 12}
    return client.post("/api/call", json=body).json()


def _say(client, call_id, speaker, text, point=None, driver=None):
    body = {"speaker": speaker, "text": text, "lang": "hi", "use_fixture": False}
    if point:
        body["gps"] = {"lat": point[0], "lng": point[1], "acc": 12}
    if driver:
        body["driver_pos"] = {"lat": driver[0], "lng": driver[1], "acc": 10}
    return client.post(f"/api/call/{call_id}/utterance", json=body).json()


def test_unmapped_stall_is_learned_shared_and_home_stays_private(client):
    token_a, token_b = "caller-a-token-0123456789", "caller-b-token-0123456789"
    a = _call(client, token_a)["call_id"]
    taught = _say(client, a, "customer", PHRASE, DOOR)
    assert taught["status"] == "ok" and taught["voice_guide"] is True  # marked at once
    assert [item["kind"] for item in taught["learned"]] == ["landmark"]
    _say(client, a, "customer", "peeche", DOOR)  # answers "which side?"
    confirmed = _say(client, a, "customer", "haan", DOOR)
    assert all(item["kind"] != "home" for item in confirmed["learned"])  # a "yes" saves no door
    saved = _say(client, a, "customer", "isse mere ghar ke roop mein save karo", DOOR)
    assert [item["kind"] for item in saved["learned"]] == ["home"]

    # Candidate only: not exported, and not offered to anyone else.
    assert client.get("/api/landmarks.geojson").json()["features"] == []
    other = _say(client, _call(client, token_b)["call_id"], "customer", PHRASE, destination(*DOOR, 90, 20))
    assert all(c["source"] != "community" for c in other["candidates"])
    # That second caller marked it too, so two independent reports now share it.
    assert len(client.get("/api/landmarks.geojson").json()["features"]) == 1

    arrived = _say(client, a, "driver", "pahunch gaya", driver=destination(*DOOR, 0, 5))
    assert arrived["intent"] == "ARRIVED"

    # Second order, different caller, 120 m away: found from our own data.
    b = _call(client, token_b)
    assert b["home_saved"] is False  # never receives A's door
    found = _say(client, b["call_id"], "customer", PHRASE, destination(*DOOR, 180, 120))
    assert found["status"] == "ok"
    assert haversine(*DOOR, found["pin"]["lat"], found["pin"]["lng"]) < 25
    assert all(c["source"] != "home_pin" for c in found["candidates"])
    assert len(client.get("/api/landmarks.geojson").json()["features"]) == 1

    # A's saved door goes straight to A's driver.
    again = _call(client, token_a)
    assert again["home_saved"] is True
    asked = _say(client, again["call_id"], "driver", "kahan ho aap?")
    assert any(x["to"] == "driver" and x["kind"] == "notify" for x in asked["actions"])

    deleted = client.delete("/api/me", headers={"X-Caller-Token": token_a}).json()
    assert deleted["deleted"]["home_pins"] == 1
    assert _call(client, token_a)["home_saved"] is False
    assert client.get("/api/landmarks.geojson").json()["features"] == []


@pytest.mark.asyncio
async def test_two_callers_make_one_trusted_landmark_between_their_reports(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "db_path", str(tmp_path / "test.db"))
    landmark = {"text": "Zorvex Bank", "name_query": "Zorvex Bank", "relation": "front_or_opposite"}
    first = await community.observe([landmark], *DOOR, 20, "customer_relation", "caller-a")
    second_point = destination(*DOOR, 90, 8)
    second = await community.observe([landmark], *second_point, 20, "customer_relation", "caller-b")
    assert first[0]["id"] == second[0]["id"]
    assert second[0]["status"] == "trusted"
    assert haversine(*DOOR, second[0]["lat"], second[0]["lng"]) < 8
    assert haversine(*second_point, second[0]["lat"], second[0]["lng"]) < 8


def test_call_landmarks_are_caller_scoped_and_exclude_home_pins(client):
    token_a, token_b = "caller-a-token-0123456789", "caller-b-token-0123456789"
    a = _call(client, token_a, DOOR)["call_id"]
    caller_a = community.caller_hash(token_a)
    landmark = {"text": "Zorvex Bank", "name_query": "Zorvex Bank", "relation": "near"}
    asyncio.run(community.observe([landmark], *DOOR, 20, "customer_relation", caller_a))
    asyncio.run(community.save_home(caller_a, *DOOR, "private door", "hi"))

    mine = client.get(f"/api/call/{a}/landmarks").json()["landmarks"]
    assert [item["name"] for item in mine] == ["Zorvex Bank"]
    assert all("digipin" not in item for item in mine)

    b = _call(client, token_b, DOOR)["call_id"]
    other = client.get(f"/api/call/{b}/landmarks").json()["landmarks"]
    assert other == []


def test_a_ride_pickup_saves_no_door_even_after_the_driver_arrives(client):
    token = "rider-token-0123456789abc"
    call_id = _call(client, token)["call_id"]
    _say(client, call_id, "customer", PHRASE, DOOR)
    _say(client, call_id, "customer", "haan", DOOR)
    arrived = _say(client, call_id, "driver", "pahunch gaya", driver=destination(*DOOR, 0, 5))
    assert arrived["intent"] == "ARRIVED"
    assert _call(client, token)["home_saved"] is False


def test_asking_to_save_before_giving_a_place_saves_nothing(client):
    token = "rider-token-0123456789abc"
    call_id = _call(client, token)["call_id"]
    reply = _say(client, call_id, "customer", "इसे मेरे घर के रूप में सेव करो")
    assert reply["intent"] == "SAVE_DOOR" and reply["status"] == "not_saved"
    assert _call(client, token)["home_saved"] is False
