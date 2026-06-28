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

import asyncio
from datetime import datetime, timedelta, timezone

import aiomqtt
from pydantic import ValidationError
from sqlalchemy import delete, text

from database import async_session
from demographics import enqueue as enqueue_demographics
from models import CrossingSnapshot, DemographicRecord, HeatmapSnapshot, TrackingEvent, ZoneCount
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

# Cap crossing_snapshots rows per camera to match the edge JPEG ring-buffer
# (NM_CAPTURE_MAX_PER_CAM, default 200). The edge deletes old image files, so
# without this the DB would keep rows pointing at files that no longer exist.
SNAPSHOT_MAX_PER_CAM = int(os.environ.get("NM_SNAPSHOT_MAX_PER_CAM", "200"))


async def _prune_snapshots(stream_id: str) -> None:
    """Keep only the newest SNAPSHOT_MAX_PER_CAM snapshot rows for one camera."""
    async with async_session() as db:
        await db.execute(
            text("""
                DELETE FROM crossing_snapshots
                WHERE stream_id = :sid AND id NOT IN (
                    SELECT id FROM crossing_snapshots
                    WHERE stream_id = :sid
                    ORDER BY event_time DESC, id DESC
                    LIMIT :keep
                )
            """),
            {"sid": stream_id, "keep": SNAPSHOT_MAX_PER_CAM},
        )
        await db.commit()

# ── Heatmap persistence ──────────────────────────────────────────────────────
# The edge publishes a windowed grid per camera ~1×/s. We sum those into a
# per-stream accumulator and a flush task writes one row per camera per minute,
# so the heatmap page can aggregate any time range without 1-row-per-second bloat.
HEATMAP_FLUSH_S = int(os.environ.get("NM_HEATMAP_FLUSH_S", "60"))
HEATMAP_RETENTION_DAYS = int(os.environ.get("NM_HEATMAP_RETENTION_DAYS", "30"))
_heatmap_accum: dict[str, dict] = {}   # stream_id → {"rows", "cols", "grid": [[float]]}


def _accumulate_heatmap(stream_id: str, grid: list) -> None:
    if not isinstance(grid, list) or not grid or not isinstance(grid[0], list):
        return
    rows, cols = len(grid), len(grid[0])
    acc = _heatmap_accum.get(stream_id)
    if acc is None or acc["rows"] != rows or acc["cols"] != cols:
        acc = {"rows": rows, "cols": cols, "grid": [[0.0] * cols for _ in range(rows)]}
        _heatmap_accum[stream_id] = acc
    agrid = acc["grid"]
    for r in range(rows):
        row_in = grid[r]
        agrid_r = agrid[r]
        for c in range(min(cols, len(row_in))):
            agrid_r[c] += float(row_in[c] or 0.0)


async def heatmap_flusher() -> None:
    """Background task: persist accumulated grids each bucket, then prune old rows."""
    while True:
        try:
            await asyncio.sleep(HEATMAP_FLUSH_S)
        except asyncio.CancelledError:
            log.info("Heatmap flusher cancelled.")
            return
        # Snapshot + clear synchronously (no await) so accumulation can't race.
        pending = _heatmap_accum.copy()
        _heatmap_accum.clear()
        rows_to_add = [
            HeatmapSnapshot(stream_id=sid, rows=a["rows"], cols=a["cols"], grid=a["grid"])
            for sid, a in pending.items()
            if any(any(cell for cell in row) for row in a["grid"])
        ]
        try:
            async with async_session() as db:
                for row in rows_to_add:
                    db.add(row)
                cutoff = datetime.now(timezone.utc) - timedelta(days=HEATMAP_RETENTION_DAYS)
                await db.execute(delete(HeatmapSnapshot).where(HeatmapSnapshot.bucket_start < cutoff))
                await db.commit()
            if rows_to_add:
                log.debug("heatmap flushed %d camera grid(s)", len(rows_to_add))
        except Exception as exc:  # noqa: BLE001
            log.error("heatmap flush failed: %s", exc)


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
        if snapshot:
            await _prune_snapshots(zone.stream_id)
        # Clean face crop (people only) → demographics worker, deduped per track.
        face_crop = payload.get("face_crop")
        if face_crop and (zone.obj_class or "person") == "person":
            enqueue_demographics(zone.stream_id, payload.get("track_id"), face_crop)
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

    elif topic == f"{TOPIC_PREFIX}/face":
        # Harvested person crop (decoupled from crossings) → demographics worker.
        # The worker dedups per (stream, track) and only persists tracks that
        # yield a face, so repeated sends for the same track are harmless.
        face_crop = payload.get("face_crop")
        if face_crop:
            enqueue_demographics(payload.get("stream_id", "unknown"),
                                 payload.get("track_id"), face_crop)

    elif topic == f"{TOPIC_PREFIX}/heatmap":
        # Per-camera grids: accumulate for the persisted historical heatmap
        # (flushed per minute), and keep the live WS broadcast for any consumers.
        stream_id = payload.get("stream_id", "unknown")
        grid = payload.get("grid", [])
        _accumulate_heatmap(stream_id, grid)
        await ws_manager.broadcast("heatmap", {"stream_id": stream_id, "grid": grid})
