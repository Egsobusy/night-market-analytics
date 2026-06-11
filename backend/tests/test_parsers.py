"""
Unit tests for the MQTT payload parsers.

Run (no DB / MQTT needed):
    cd backend && python -m pytest tests/ -v
"""

import pytest

from parsers import parse_analytics, parse_crossing

W, H = 1920, 1088


# ── parse_analytics ──────────────────────────────────────────────────────────

def test_parse_analytics_nested_sensor_and_bbox():
    payload = {
        "sensor": {"id": "cam0"},
        "object": {
            "id": 7,
            "bbox": {"topleftx": 100, "toplefty": 200, "bottomrightx": 300, "bottomrighty": 600},
        },
        "analyticsModule": {"gender": "male", "age_group": "adult", "attr_confidence": 0.8},
    }
    event, demo = parse_analytics(payload, W, H)
    assert event.stream_id == "cam0"
    assert event.track_id == 7
    assert event.bbox_width == 200
    assert event.bbox_height == 400
    assert event.x == pytest.approx(200 / W)
    assert event.y == pytest.approx(400 / H)
    assert demo is not None
    assert demo.gender == "male"
    assert demo.age_group == "adult"
    assert demo.confidence == 0.8


def test_parse_analytics_flat_sensor_id():
    payload = {"sensorId": "cam1", "object": {"id": 3, "bbox": {}}}
    event, demo = parse_analytics(payload, W, H)
    assert event.stream_id == "cam1"
    assert event.track_id == 3
    assert demo is None


def test_parse_analytics_missing_bbox_gives_none_coords():
    payload = {"sensor": {"id": "cam0"}, "object": {"id": 1}}
    event, _ = parse_analytics(payload, W, H)
    assert event.x is None
    assert event.y is None
    assert event.bbox_width is None


def test_parse_analytics_resolution_independent():
    """Centroid normalisation must follow the supplied frame dims, not a constant."""
    payload = {"sensor": {"id": "c"}, "object": {"id": 1,
               "bbox": {"topleftx": 0, "toplefty": 0, "bottomrightx": 640, "bottomrighty": 480}}}
    event, _ = parse_analytics(payload, 640, 480)
    assert event.x == pytest.approx(0.5)
    assert event.y == pytest.approx(0.5)


def test_parse_analytics_unknown_sensor_defaults():
    event, _ = parse_analytics({"object": {"id": 1, "bbox": {}}}, W, H)
    assert event.stream_id == "unknown"


# ── parse_crossing ───────────────────────────────────────────────────────────

def test_parse_crossing_in():
    zone = parse_crossing("night-market/events/in",
                          {"source_id": 0, "line_id": "entrance-main"})
    assert zone.direction == "in"
    assert zone.zone_id == "entrance-main"
    assert zone.stream_id == "0"
    assert zone.count == 1


def test_parse_crossing_out():
    zone = parse_crossing("night-market/events/out", {"source_id": 2, "line_id": "stall-row-A"})
    assert zone.direction == "out"
    assert zone.stream_id == "2"


def test_parse_crossing_missing_fields_defaults():
    zone = parse_crossing("night-market/events/in", {})
    assert zone.zone_id == "unknown"
    assert zone.stream_id == "unknown"
