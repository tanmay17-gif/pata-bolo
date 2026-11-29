from backend.app.geo import bearing, haversine
from backend.app.offset import estimate_landmark

HERE = (19.0760, 72.8777)


def _north_south_road_east_of_here():
    lng = HERE[1] + 10 / (111_320 * 0.945)  # 10 m to the east
    return [{"type": "way", "tags": {"highway": "residential"}, "geometry": [
        {"lat": HERE[0] - 0.001, "lon": lng}, {"lat": HERE[0] + 0.001, "lon": lng}]}]


def _check(direction, expected_bearing, metres, **kwargs):
    estimate = estimate_landmark(*HERE, _north_south_road_east_of_here(), direction, **kwargs)
    turn = abs(bearing(*HERE, estimate.lat, estimate.lng) - expected_bearing)
    assert min(turn, 360 - turn) < 2
    assert abs(haversine(*HERE, estimate.lat, estimate.lng) - metres) < 1


def test_front_is_across_the_road():
    _check("front", 90, 20)


def test_left_right_and_behind_are_relative_to_facing_the_road():
    _check("left", 0, 15)
    _check("right", 180, 15)
    _check("behind", 270, 15)


def test_a_spoken_distance_wins():
    _check("front", 90, 30, distance_m=30)


def test_without_a_road_the_phone_heading_is_used():
    estimate = estimate_landmark(*HERE, [], "front", heading_deg=90)
    assert estimate.method == "compass"
    assert abs(bearing(*HERE, estimate.lat, estimate.lng) - 90) < 2


def test_with_no_road_and_no_heading_no_direction_is_invented():
    estimate = estimate_landmark(*HERE, [], "left")
    assert (estimate.lat, estimate.lng, estimate.method) == (*HERE, "at_customer")
