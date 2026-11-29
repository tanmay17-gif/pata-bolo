"""Spoken answers in all four languages."""
import pytest

from backend.app.voice_answers import parse_direction, parse_distance_m, parse_yes_no, wants_door_saved


@pytest.mark.parametrize("text,direction", [
    ("saamne hai", "front"), ("सामने", "front"), ("in front of me", "front"), ("समोर आहे", "front"), ("எதிரில்", "front"),
    ("left side", "left"), ("बाईं तरफ़", "left"), ("डाव्या बाजूला", "left"), ("இடது பக்கம்", "left"),
    ("दाएँ", "right"), ("उजव्या बाजूला", "right"), ("valathu", "right"), ("पीछे", "behind"), ("pinnadi", "behind"),
    ("left ya right", None), ("pata nahi", None),
])
def test_direction(text, direction):
    assert parse_direction(text) == direction


@pytest.mark.parametrize("text,answer", [
    ("haan", True), ("yes that is right", True), ("हो बरोबर", True), ("ஆமா", True), ("sari", True),
    ("nahi", False), ("that is not right", False), ("नाही", False), ("இல்லை", False),
    ("hoon station ke paas", None), ("phir se bolo, kya kaha", None), ("बीस कदम", None), ("pata nahi kya", None), ("I am not sure", None),
])
def test_yes_no(text, answer):
    assert parse_yes_no(text) == answer


@pytest.mark.parametrize("text,metres", [
    ("bees kadam", 15), ("twenty five steps", 18.75), ("पचास मीटर", 50), ("पाँच कदम", 3.75),
    ("saat kadam", 5.25), ("aath meter", 8), ("पन्नास पावलं", 37.5), ("वीस पावले", 15),
    ("இருபது காலடி", 15), ("இருபது அடி", 6), ("anju meter", 5), ("20m", 20), ("२० कदम", 15),
    ("twenty", 15), ("ek sau meter", 100), ("do kadam", 2), ("bilkul paas", 3), ("5000 meter", 150),
    ("I don't know", None), ("मुझे नहीं पता", None),
])
def test_distance(text, metres):
    assert parse_distance_m(text) == (None if metres is None else pytest.approx(metres))


@pytest.mark.parametrize("text,wanted", [
    ("This is my current spot. Save as the door", True), ("Save this as my door", True),
    ("इसे मेरे घर के रूप में सेव करो", True), ("yeh mera ghar hai, yaad rakhna", True),
    ("हे माझे घर म्हणून जतन करा", True), ("இதை என் வீடாக சேமி", True), ("idhu en veedu, save pannunga", True),
    ("main ghar ke saamne hoon", False), ("haan", False), ("I am near the Door Mart", False),
    ("save karo", False),
])
def test_save_door_request(text, wanted):
    assert wants_door_saved(text) is wanted
