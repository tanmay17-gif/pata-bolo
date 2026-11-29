"""Whole calls: an unmapped landmark placed by voice alone, in each language."""
# ruff: noqa: F811  (pytest fixture imported from test_community)
import asyncio

import pytest

from backend.app import community, layer
from backend.app.geo import bearing, destination, haversine
from backend.tests.test_community import DOOR, _call, client  # noqa: F401  (client is a fixture)


@pytest.fixture
def roads(monkeypatch):
    async def local_roads(*_a, **_k):
        lng = DOOR[1] + 10 / (111_320 * 0.945)
        return {"elements": [{
            "type": "way", "tags": {"highway": "residential"},
            "geometry": [{"lat": DOOR[0] - 0.001, "lon": lng}, {"lat": DOOR[0] + 0.001, "lon": lng}],
        }]}

    monkeypatch.setattr(layer, "get_local_index", local_roads)


def _say(client, call_id, lang, text, acc=10):
    return client.post(f"/api/call/{call_id}/utterance", json={
        "speaker": "customer", "text": text, "lang": lang, "use_fixture": False,
        "gps": {"lat": DOOR[0], "lng": DOOR[1], "acc": acc},
    }).json()


def _ask(response):
    return next(a["text"] for a in response["actions"] if a["kind"] == "ask")


def _saved():
    return asyncio.run(community.nearby(*DOOR, 300, community.caller_hash("caller-a-token-0123456789")))


def _start(client, lang):
    body = {"customer_lang": lang, "driver_lang": "hi", "caller_token": "caller-a-token-0123456789"}
    return client.post("/api/call", json=body).json()["call_id"]


def _to_driver(response):
    return any(a["to"] == "driver" and a["kind"] == "notify" for a in response["actions"])


@pytest.mark.parametrize("lang,first,answer", [
    ("hi", "Main SR Tower ke saamne hoon", "saamne"),
    ("hi", "मैं टाटा एनिमल हॉस्पिटल के सामने हूँ", "सामने"),
    ("en", "I am in front of SR Tower", "in front"),
    ("mr", "मी झोर्वेक्स बँकेच्या समोर आहे", "समोर"),
    ("ta", "நான் ஸோர்வெக்ஸ் பேங்க் எதிரில் இருக்கேன்", "முன்னால்"),
])
def test_unmapped_place_is_marked_at_once_then_asks_one_question(client, roads, lang, first, answer):
    call_id = _start(client, lang)
    marked = _say(client, call_id, lang, first)
    assert marked["status"] == "ok" and marked["voice_guide"] is True
    assert _to_driver(marked)
    assert haversine(*DOOR, marked["pin"]["lat"], marked["pin"]["lng"]) < 1  # the door is the live fix
    assert len(_saved()) == 1  # already saved, before any answer
    assert "?" in _ask(marked)

    done = _say(client, call_id, lang, answer)
    assert done["voice_guide"] is False
    (landmark,) = _saved()
    assert abs(bearing(*DOOR, landmark["lat"], landmark["lng"]) - 90) < 3  # across the road


def test_the_answer_moves_the_same_landmark(client, roads):
    call_id = _start(client, "hi")
    _say(client, call_id, "hi", "Main SR Tower ke paas hoon")
    _say(client, call_id, "hi", "left mein")
    (landmark,) = _saved()
    assert landmark["lat"] > DOOR[0]  # facing the road (east), left is north


def test_yes_keeps_it_and_no_removes_it(client, roads):
    call_id = _start(client, "en")
    _say(client, call_id, "en", "I am in front of SR Tower")
    assert _say(client, call_id, "en", "yes")["voice_guide"] is False
    assert len(_saved()) == 1

    call_id = _start(client, "en")
    _say(client, call_id, "en", "I am in front of Quanta Medical")
    assert _say(client, call_id, "en", "no")["landmark_removed"] is True
    assert [item["name_raw"] for item in _saved()] == ["sr tower"]


def test_two_unclear_answers_keep_the_mark(client, roads):
    call_id = _start(client, "hi")
    _say(client, call_id, "hi", "Main SR Tower ke saamne hoon")
    assert _say(client, call_id, "hi", "pata nahi kya")["voice_guide"] is True
    assert _say(client, call_id, "hi", "kuch samajh")["voice_guide"] is False
    assert len(_saved()) == 1


def test_a_rough_fix_still_marks_but_says_it_is_rough(client, roads):
    call_id = _start(client, "en")
    marked = _say(client, call_id, "en", "I am in front of SR Tower", acc=300)
    assert marked["status"] == "ok" and marked["pin"]["radius_m"] == 300
    assert marked["landmark_estimate"]["radius_m"] >= 300


def test_without_a_usable_fix_nothing_is_marked(client, roads):
    call_id = _start(client, "en")
    asked = _say(client, call_id, "en", "I am in front of SR Tower", acc=900)
    assert asked["voice_guide"] is False and not _to_driver(asked)
    assert _saved() == []


def test_a_new_location_sentence_replaces_the_question(client, roads):
    call_id = _start(client, "hi")
    _say(client, call_id, "hi", "Main SR Tower ke saamne hoon")
    again = _say(client, call_id, "hi", "nahi, main Quanta Medical ke paas hoon")
    assert again["intent"] == "LOCATE_CUSTOMER"
    assert "Quanta" in _ask(again)


def test_dragging_the_pin_moves_the_landmark_and_beats_the_rough_fix(client, roads):
    call_id = _start(client, "en")
    _say(client, call_id, "en", "I am in front of SR Tower", acc=120)
    spot = destination(*DOOR, 0, 200)
    moved = client.post(f"/api/call/{call_id}/utterance", json={
        "speaker": "customer", "text": "Use this map point", "lang": "en", "use_fixture": False,
        "selected_pin": {"lat": spot[0], "lng": spot[1], "acc": 15},
        "selected_source": "drag", "selected_name": "Map selection",
    }).json()
    assert moved["pin"]["place_name"] == "Sr Tower" and moved["voice_guide"] is True
    (landmark,) = _saved()
    assert haversine(*spot, landmark["lat"], landmark["lng"]) < 40  # moved with the customer

    # The phone still reports the old rough place: the corrected spot wins.
    _say(client, call_id, "en", "in front", acc=120)
    (landmark,) = _saved()
    assert haversine(*spot, landmark["lat"], landmark["lng"]) < 40
