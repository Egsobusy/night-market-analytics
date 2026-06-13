"""
Pure parsing functions for inbound MQTT payloads.

Kept free of any I/O (no MQTT, no DB, no ORM) so they can be unit-tested in
isolation with sample payloads.  Each function returns a validated Pydantic
``*Create`` schema; the consumer maps those to ORM rows.

The old consumer normalised bbox centroids by hardcoded 1920/1088 literals,
which silently broke if the muxer resolution changed.  Frame dimensions are now
explicit parameters supplied by the caller from shared config (NM_MUXER_W/H),
matching the edge ``AppConfig`` so both sides agree on the coordinate space.
"""

from __future__ import annotations

from typing import Optional, Tuple

from schemas import DemographicCreate, TrackingEventCreate, ZoneCountCreate


def _sensor_id(payload: dict) -> str:
    sens = payload.get("sensor", payload.get("sensorId", "unknown"))
    if isinstance(sens, dict):
        sens = sens.get("id", "unknown")
    return str(sens)


def parse_analytics(
    payload: dict,
    frame_w: int,
    frame_h: int,
) -> Tuple[TrackingEventCreate, Optional[DemographicCreate]]:
    """
    Parse a DeepStream PAYLOAD_DEEPSTREAM_MINIMAL message into a tracking event
    and (optionally) a demographic record.

    Tolerates the two payload shapes nvmsgconv can emit (``object`` /
    ``sensor`` nested vs flat ``sensorId``).
    """
    obj = payload.get("object", {})
    sensor = _sensor_id(payload)

    bbox = obj.get("bbox", {})
    left = bbox.get("topleftx")
    top = bbox.get("toplefty")
    right = bbox.get("bottomrightx")
    bottom = bbox.get("bottomrighty")

    has_x = left is not None and right is not None
    has_y = top is not None and bottom is not None
    width = (right - left) if has_x else None
    height = (bottom - top) if has_y else None
    cx = ((left + right) / 2 / frame_w) if (has_x and frame_w) else None
    cy = ((top + bottom) / 2 / frame_h) if (has_y and frame_h) else None

    try:
        track_id = int(obj.get("id", 0))
    except (TypeError, ValueError):
        track_id = 0

    event = TrackingEventCreate(
        stream_id=sensor,
        track_id=track_id,
        event_type=payload.get("event", {}).get("type", "position"),
        x=cx,
        y=cy,
        bbox_left=left,
        bbox_top=top,
        bbox_width=width,
        bbox_height=height,
    )

    analytics = payload.get("analyticsModule", {})
    age_group = analytics.get("age_group")
    gender = analytics.get("gender")
    demo = None
    if age_group or gender:
        demo = DemographicCreate(
            stream_id=sensor,
            track_id=track_id,
            age_group=age_group,
            gender=gender,
            confidence=analytics.get("attr_confidence"),
        )

    return event, demo


def parse_crossing(topic: str, payload: dict) -> ZoneCountCreate:
    """Parse a night-market/events/{in,out} line-crossing message."""
    direction = "in" if topic.endswith("/in") else "out"
    stream_id = payload.get("stream_name") or str(payload.get("source_id", "unknown"))
    return ZoneCountCreate(
        stream_id=str(stream_id),
        zone_id=str(payload.get("line_id", "unknown")),
        count=1,
        direction=direction,
        obj_class=payload.get("class"),
    )
