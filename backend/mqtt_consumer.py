"""
Async MQTT consumer — bridges Mosquitto → PostgreSQL + WebSocket.

Topic routing
─────────────
  night-market/analytics      DeepStream nvmsgbroker per-object metadata
                               → TrackingEvent rows
  night-market/events/in      Line-crossing IN  (from deepstream_app probe)
  night-market/events/out     Line-crossing OUT (from deepstream_app probe)
                               → ZoneCount rows + WS broadcast
  night-market/heatmap        2-D density grid  (from deepstream_app probe)
                               → WS broadcast only (not persisted to DB)
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone

import aiomqtt

from database import async_session
from models import DemographicRecord, TrackingEvent, ZoneCount
from websocket_manager import manager as ws_manager

log = logging.getLogger("mqtt")

MQTT_HOST = os.environ.get("MQTT_BROKER_HOST", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_BROKER_PORT", "1883"))
RECONNECT_DELAY = 5   # seconds between reconnect attempts


# ─────────────────────────────────────────────────────────────────────────────
# Parsers for each topic
# ─────────────────────────────────────────────────────────────────────────────

def _parse_analytics(payload: dict) -> tuple[TrackingEvent | None, DemographicRecord | None]:
    """
    Parse a DeepStream PAYLOAD_DEEPSTREAM_MINIMAL message.

    Handles both single-object format and the 'object' key schema.
    Returns a (TrackingEvent, optional DemographicRecord) pair.
    """
    obj  = payload.get("object", {})
    sens = payload.get("sensor", payload.get("sensorId", "unknown"))
    if isinstance(sens, dict):
        sens = sens.get("id", "unknown")

    bbox     = obj.get("bbox", {})
    left     = bbox.get("topleftx")
    top      = bbox.get("toplefty")
    right    = bbox.get("bottomrightx")
    bottom   = bbox.get("bottomrighty")
    width    = (right - left) if (right is not None and left is not None) else None
    height   = (bottom - top) if (bottom is not None and top is not None) else None
    cx       = (left + right) / 2 / 1920 if (left is not None and right is not None) else None
    cy       = (top + bottom) / 2 / 1088 if (top is not None and bottom is not None) else None
    track_id = int(obj.get("id", 0))

    event = TrackingEvent(
        stream_id   = str(sens),
        track_id    = track_id,
        event_type  = payload.get("event", {}).get("type", "position"),
        x           = cx,
        y           = cy,
        bbox_left   = left,
        bbox_top    = top,
        bbox_width  = width,
        bbox_height = height,
    )

    # Secondary classifier attributes appended by SGIE
    analytics = payload.get("analyticsModule", {})
    age_group = analytics.get("age_group")
    gender    = analytics.get("gender")
    conf      = analytics.get("attr_confidence")

    demo = None
    if age_group or gender:
        demo = DemographicRecord(
            stream_id  = str(sens),
            track_id   = track_id,
            age_group  = age_group,
            gender     = gender,
            confidence = conf,
        )

    return event, demo


def _parse_crossing(topic: str, payload: dict) -> ZoneCount:
    direction = "in" if topic.endswith("/in") else "out"
    return ZoneCount(
        stream_id = str(payload.get("source_id", "unknown")),
        zone_id   = payload.get("line_id", "unknown"),
        count     = 1,
        direction = direction,
    )


# ─────────────────────────────────────────────────────────────────────────────
# DB write helpers
# ─────────────────────────────────────────────────────────────────────────────

async def _persist(*rows) -> None:
    async with async_session() as session:
        for row in rows:
            if row is not None:
                session.add(row)
        await session.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Main consumer loop  (runs as a background asyncio task)
# ─────────────────────────────────────────────────────────────────────────────

async def consume() -> None:
    """
    Connects to Mosquitto, subscribes to all night-market topics, and
    dispatches each message to the appropriate parser + DB writer + WS broadcast.
    Reconnects automatically on any connection error.
    """
    while True:
        try:
            async with aiomqtt.Client(
                hostname=MQTT_HOST,
                port=MQTT_PORT,
                identifier="fastapi-consumer",
                clean_session=True,
            ) as client:
                await client.subscribe("night-market/#", qos=0)
                log.info("MQTT subscribed  →  night-market/#  @ %s:%d", MQTT_HOST, MQTT_PORT)

                async for message in client.messages:
                    topic   = str(message.topic)
                    raw     = message.payload.decode("utf-8", errors="replace")

                    try:
                        payload = json.loads(raw)
                    except json.JSONDecodeError:
                        log.debug("Non-JSON on %s — skipped", topic)
                        continue

                    try:
                        await _dispatch(topic, payload)
                    except Exception as exc:
                        log.error("Dispatch error on %s: %s", topic, exc)

        except aiomqtt.MqttError as exc:
            log.warning("MQTT error: %s — reconnecting in %ds…", exc, RECONNECT_DELAY)
            await asyncio.sleep(RECONNECT_DELAY)
        except asyncio.CancelledError:
            log.info("MQTT consumer cancelled.")
            return


async def _dispatch(topic: str, payload: dict) -> None:
    if topic == "night-market/analytics":
        event, demo = _parse_analytics(payload)
        await _persist(event, demo)
        # Broadcast lightweight summary to WebSocket clients
        await ws_manager.broadcast("analytics", {
            "stream_id": event.stream_id,
            "track_id":  event.track_id,
            "event_type":event.event_type,
            "x": event.x,
            "y": event.y,
        })

    elif topic in ("night-market/events/in", "night-market/events/out"):
        zone = _parse_crossing(topic, payload)
        await _persist(zone)
        await ws_manager.broadcast("crossing", {
            "line_id":   zone.zone_id,
            "direction": zone.direction,
            "stream_id": zone.stream_id,
            "timestamp": payload.get("timestamp"),
        })
        log.info("crossing | %-3s  line=%-20s src=%s",
                 zone.direction.upper(), zone.zone_id, zone.stream_id)

    elif topic == "night-market/heatmap":
        # Heatmap is not persisted — broadcast only
        await ws_manager.broadcast("heatmap", payload)
