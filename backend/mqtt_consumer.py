"""
Async MQTT consumer — bridges Mosquitto → PostgreSQL + WebSocket.

Topic routing
─────────────
  night-market/analytics      DeepStream nvmsgbroker per-object metadata
                               → TrackingEvent (+ DemographicRecord) rows
  night-market/events/{in,out} Line-crossing events (from the analytics probe)
                               → ZoneCount rows + WS broadcast
  night-market/heatmap        2-D density grid (from the analytics probe)
                               → WS broadcast only (not persisted)

Parsing is delegated to ``parsers.py`` (pure, unit-tested); this module only
handles connection, dispatch, persistence and broadcast.
"""

import asyncio
import json
import logging
import os

import aiomqtt
from pydantic import ValidationError

from database import async_session
from models import CrossingSnapshot, DemographicRecord, TrackingEvent, ZoneCount
from parsers import parse_analytics, parse_crossing
from websocket_manager import manager as ws_manager

log = logging.getLogger("mqtt")

MQTT_HOST = os.environ.get("MQTT_BROKER_HOST", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_BROKER_PORT", "1883"))
TOPIC_PREFIX = os.environ.get("NM_TOPIC_PREFIX", "night-market")
# Shared with the edge AppConfig so both sides agree on the coordinate space.
MUXER_W = int(os.environ.get("NM_MUXER_W", "1920"))
MUXER_H = int(os.environ.get("NM_MUXER_H", "1088"))
RECONNECT_DELAY = 5  # seconds


async def _persist(*rows) -> None:
    async with async_session() as session:
        for row in rows:
            if row is not None:
                session.add(row)
        await session.commit()


async def consume() -> None:
    """Connect, subscribe to all topics, dispatch each message. Auto-reconnects."""
    sub = f"{TOPIC_PREFIX}/#"
    while True:
        try:
            async with aiomqtt.Client(
                hostname=MQTT_HOST, port=MQTT_PORT,
                identifier="fastapi-consumer", clean_session=True,
            ) as client:
                await client.subscribe(sub, qos=0)
                log.info("MQTT subscribed → %s @ %s:%d", sub, MQTT_HOST, MQTT_PORT)

                async for message in client.messages:
                    topic = str(message.topic)
                    raw = message.payload.decode("utf-8", errors="replace")
                    try:
                        payload = json.loads(raw)
                    except json.JSONDecodeError:
                        log.debug("Non-JSON on %s — skipped", topic)
                        continue
                    try:
                        await _dispatch(topic, payload)
                    except ValidationError as exc:
                        log.warning("Schema validation failed on %s: %s", topic, exc)
                    except Exception as exc:  # noqa: BLE001
                        log.error("Dispatch error on %s: %s", topic, exc)

        except aiomqtt.MqttError as exc:
            log.warning("MQTT error: %s — reconnecting in %ds…", exc, RECONNECT_DELAY)
            await asyncio.sleep(RECONNECT_DELAY)
        except asyncio.CancelledError:
            log.info("MQTT consumer cancelled.")
            return


async def _dispatch(topic: str, payload: dict) -> None:
    if topic == f"{TOPIC_PREFIX}/analytics":
        event, demo = parse_analytics(payload, MUXER_W, MUXER_H)
        await _persist(
            TrackingEvent(**event.model_dump()),
            DemographicRecord(**demo.model_dump()) if demo else None,
        )
        await ws_manager.broadcast("analytics", {
            "stream_id": event.stream_id,
            "track_id": event.track_id,
            "event_type": event.event_type,
            "x": event.x,
            "y": event.y,
        })

    elif topic in (f"{TOPIC_PREFIX}/events/in", f"{TOPIC_PREFIX}/events/out"):
        zone = parse_crossing(topic, payload)
        snapshot = payload.get("snapshot")
        rows = [ZoneCount(**zone.model_dump())]
        if snapshot:
            rows.append(CrossingSnapshot(
                stream_id=zone.stream_id, line_id=zone.zone_id,
                direction=zone.direction, obj_class=zone.obj_class,
                track_id=payload.get("track_id"), image_path=snapshot,
            ))
        await _persist(*rows)
        await ws_manager.broadcast("crossing", {
            "line_id": zone.zone_id,
            "direction": zone.direction,
            "stream_id": zone.stream_id,
            "class": zone.obj_class or "person",
            "snapshot": snapshot,
            "timestamp": payload.get("timestamp"),
        })
        log.info("crossing | %-3s line=%-16s class=%-10s src=%s%s",
                 (zone.direction or "").upper(), zone.zone_id,
                 zone.obj_class or "?", zone.stream_id, " [snap]" if snapshot else "")

    elif topic == f"{TOPIC_PREFIX}/heatmap":
        # Per-camera grids: the frontend filters by stream_id and overlays the
        # density on that camera's live video.
        await ws_manager.broadcast("heatmap", {
            "stream_id": payload.get("stream_id", "unknown"),
            "grid": payload.get("grid", []),
        })
