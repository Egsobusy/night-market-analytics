#!/usr/bin/env python3
"""
Night Market Analytics — DeepStream pipeline (multi-camera, batched)
====================================================================
One GStreamer process batches N camera sources through a single GPU context:

    uridecodebin × N ─► nvstreammux(batch=N) ─► nvinfer(PGIE)
        ─► nvtracker ─► [nvinfer(SGIE)] ─► [analytics pad-probe]
        ─► nvstreamdemux ─► per-source: nvvideoconvert ─► nvdsosd
                            ─► nvv4l2h264enc ─► udpsink (→ GstRtspServer → MediaMTX)

Analytics payloads (night-market/analytics) are published directly from the
probe via paho, one message per detected object every heatmap_interval batches.
This bypasses nvmsgbroker, which loses NvDsBatchMeta on tee branches due to
GstBaseTransform's buffer COW copy not preserving GstMeta.

Why batched (vs one process per camera)
---------------------------------------
For 2–3 cameras a single batched pipeline shares one GPU context and one
inference/tracking pass across all streams (the pattern the production ASCS
edge converged on), instead of N independent processes each with batch-size 1.
The analytics probe reads ``NvDsBatchMeta`` once per batch and fans per-source
results out by ``source_id``.

All pyds-free logic lives in ``analytics.py`` (unit-tested); this file is the
thin GStreamer/pyds adapter plus MQTT egress.

Usage
-----
  # single file
  python3 main.py --source file:///data/videos/walking.mp4

  # two cameras, named cam0 / cam1
  python3 main.py --source rtsp://camA/stream --source rtsp://camB/stream \
                  --stream-name cam0 --stream-name cam1 --tracker nvdcf

  # headless benchmark (no RTSP egress)
  python3 main.py --source file:///data/videos/walking.mp4 --no-rtsp
"""

from __future__ import annotations

import argparse
import datetime
import json
import logging
import signal
import sys
import time
import urllib.request
from collections import deque
from pathlib import Path
from typing import Deque, Dict, List

import paho.mqtt.client as mqtt

import gi
gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstRtspServer  # noqa: E402

import pyds  # noqa: E402

from analytics import (  # noqa: E402
    HeatmapAccumulator,
    LineCrossingTracker,
    StaticTrackSuppressor,
    StatsCollector,
    TrackRegistry,
    VirtualLine,
    load_lines,
)
from captures import CaptureStore, annotate_crossing, crop_person  # noqa: E402
from config import AppConfig  # noqa: E402

logging.basicConfig(
    format="%(asctime)s [%(levelname)-8s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("ds-main")

# ── Paths (relative to this file → /app inside the container) ────────────────
APP_DIR = Path(__file__).resolve().parent
PGIE_CONFIGS = {
    "yolo26": str(APP_DIR / "config_infer_primary.txt"),
    "rtdetr": str(APP_DIR / "config_infer_rtdetr.txt"),
}
SGIE_CONFIG = str(APP_DIR / "sgie_config.txt")
TRACKER_TEMPLATE = str(APP_DIR / "tracker_configs" / "config_tracker_{tracker}.yml")
LINES_CONFIG = str(APP_DIR / "config_lines.json")
DS_LIB = "/opt/nvidia/deepstream/deepstream/lib"
TRACKER_LIB = f"{DS_LIB}/libnvds_nvmultiobjecttracker.so"
SGIE_ENGINE = "/app/models/sgie/model.engine"
RTSP_SERVER_PORT = "8556"  # DeepStream-internal RTSP server; MediaMTX pulls from here

# Finetuned model class ids → readable names (yolo26m + rtdetr share this mapping).
CLASS_NAMES = {0: "car", 1: "motorcycle", 2: "person"}


# =============================================================================
# MQTT publisher (paho) — analytics telemetry (crossing events + heatmap)
# =============================================================================

class MQTTPublisher:
    """Non-blocking paho-mqtt wrapper for analytics telemetry."""

    def __init__(self, host: str, port: int) -> None:
        self._client = mqtt.Client(client_id="deepstream-analytics", clean_session=True)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._host = host
        self._port = port
        self._ready = False

    def connect(self) -> None:
        try:
            self._client.connect(self._host, self._port, keepalive=60)
        except Exception as exc:  # noqa: BLE001
            log.warning("MQTT connect failed (%s) — will retry automatically", exc)
            return
        # paho 1.6.x loop_start() / loop_forever() both trigger a reconnect
        # storm (a new CONNECT every second while already connected). Drive the
        # paho network loop from GLib's main loop via a 100 ms timeout instead —
        # single-threaded, no auto-reconnect race.
        GLib.timeout_add(100, self._loop_tick)

    def _loop_tick(self) -> bool:
        rc = self._client.loop(timeout=0)
        if rc not in (0, mqtt.MQTT_ERR_AGAIN if hasattr(mqtt, "MQTT_ERR_AGAIN") else -1):
            self._ready = False
            log.warning("MQTT loop error (rc=%d) — reconnecting in 5s", rc)
            GLib.timeout_add(5000, self._reconnect_tick)
            return False  # stop this tick
        return True  # SOURCE_CONTINUE

    def _reconnect_tick(self) -> bool:
        try:
            self._client.reconnect()
            GLib.timeout_add(100, self._loop_tick)
            return False  # SOURCE_REMOVE — reconnect tick done
        except Exception as exc:  # noqa: BLE001
            log.warning("MQTT reconnect failed (%s) — retrying in 5s", exc)
            return True  # retry in 5s

    def disconnect(self) -> None:
        self._client.disconnect()

    def _on_connect(self, client, userdata, flags, rc: int) -> None:
        self._ready = rc == 0
        if self._ready:
            log.info("MQTT connected → %s:%d", self._host, self._port)
        else:
            log.warning("MQTT connection refused (rc=%d)", rc)

    def _on_disconnect(self, client, userdata, rc: int) -> None:
        self._ready = False
        if rc != 0:
            log.warning("MQTT unexpected disconnect (rc=%d) — reconnecting…", rc)

    def publish(self, topic: str, payload: dict, qos: int = 0) -> None:
        if not self._ready:
            return
        try:
            self._client.publish(topic, json.dumps(payload, separators=(",", ":")), qos=qos)
        except Exception as exc:  # noqa: BLE001
            log.debug("MQTT publish error on '%s': %s", topic, exc)


# =============================================================================
# Crossing snapshot encoding (proof images)
# =============================================================================

def _encode_crossing_crop(
    frame_bgr, rect_xywh, line: VirtualLine, direction: str, label: str,
    muxer_w: int, muxer_h: int, quality: int,
):
    """Annotate the crop and JPEG-encode it → bytes (or None)."""
    import cv2  # lazy — edge container only
    p1 = (line.p1[0] * muxer_w, line.p1[1] * muxer_h)
    p2 = (line.p2[0] * muxer_w, line.p2[1] * muxer_h)
    crop = annotate_crossing(frame_bgr, rect_xywh, p1, p2, direction, label)
    if crop is None:
        return None
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes() if ok else None


def _capture_event(evt, rect, frame_bgr, lines, cfg, store, stream_name, track_id):
    """Encode + store a proof image for one crossing event. Returns relpath/None."""
    if frame_bgr is None:
        return None
    line = next((l for l in lines if l.line_id == evt["line_id"]), None)
    if line is None:
        return None
    label = f"{evt.get('class', '?')} #{track_id}"
    jpeg = _encode_crossing_crop(
        frame_bgr, (rect.left, rect.top, rect.width, rect.height),
        line, evt["direction"], label, cfg.muxer_w, cfg.muxer_h, cfg.capture_jpeg_quality,
    )
    if not jpeg:
        return None
    ts = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%S_%f")[:-3]
    basename = f"{ts}_{track_id}_{evt['direction']}.jpg"
    try:
        return store.store(stream_name, jpeg, basename)
    except Exception as exc:  # noqa: BLE001
        log.debug("snapshot store failed: %s", exc)
        return None


def _capture_face_event(box, frame_bgr, cfg, store, stream_name, track_id):
    """Store a CLEAN person crop (no overlays) for backend demographics.

    ``box`` is a ``(left, top, width, height)`` tuple in muxer pixels. Saved
    under a ``<stream>/faces`` sub-ring-buffer so it gets its own bounded
    rotation and is served from the shared /captures volume; the backend's
    demographics worker reads it, runs face detect + age/gender/emotion, deduped
    per (stream, track). Returns the relpath (``<stream>/faces/<file>``) or None.
    """
    if frame_bgr is None:
        return None
    import cv2  # lazy — edge container only
    crop = crop_person(frame_bgr, box)
    if crop is None:
        return None
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, cfg.capture_jpeg_quality])
    if not ok:
        return None
    ts = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%S_%f")[:-3]
    basename = f"{ts}_{track_id}.jpg"
    try:
        return store.store(f"{stream_name}/faces", buf.tobytes(), basename)
    except Exception as exc:  # noqa: BLE001
        log.debug("face crop store failed: %s", exc)
        return None


# =============================================================================
# GStreamer pad probe — reads batched metadata, drives analytics
# =============================================================================

def make_analytics_probe(
    cfg: AppConfig,
    mqtt_pub: MQTTPublisher,
    heatmaps: Dict[int, HeatmapAccumulator],
    crossing: LineCrossingTracker,
    registry: TrackRegistry,
    stats: StatsCollector,
    suppressor: "StaticTrackSuppressor | None" = None,
    stream_names: List[str] | None = None,
    capture_store: "CaptureStore | None" = None,
    capture_streams: "set | None" = None,
    thresholds: "dict | None" = None,
):
    """Factory → BUFFER pad-probe callback attached to the batched buffer.

    ``heatmaps`` is one accumulator per source — a single global grid would
    overlay the densities of unrelated scenes into meaningless noise.

    ``thresholds`` is a mutable {class_name: min_confidence} dict (e.g.
    {"person": 0.45}). Objects below their class threshold are removed from the
    frame meta so the drawn OSD box, counting and heatmap all agree. The dict is
    mutated in place by the hot-reload poller, so threshold changes apply live.
    """

    _names: List[str] = list(stream_names or [])
    _thresholds = thresholds if thresholds is not None else {}

    def _name(src_id: int) -> str:
        return _names[src_id] if src_id < len(_names) else f"src_{src_id}"

    state = {"batch_idx": 0}
    class_hist: Dict[str, int] = {}
    capture_off = {"v": capture_store is None}   # disables itself if surface unmappable
    _capture_streams = capture_streams if capture_streams is not None else set()
    # Bounded LRU of (src_id, track_id) already given a demographics face crop,
    # so a person crossing several lines is only sampled once on the edge (the
    # backend dedups again per track). deque caps memory across long runs.
    face_seen: set = set()
    face_order: Deque = deque(maxlen=4096)

    def _probe(pad, info, _user_data) -> Gst.PadProbeReturn:
        buf = info.get_buffer()
        if not buf:
            return Gst.PadProbeReturn.OK

        batch_meta = pyds.gst_buffer_get_nvds_batch_meta(hash(buf))
        if not batch_meta:
            return Gst.PadProbeReturn.OK

        state["batch_idx"] += 1
        batch_idx = state["batch_idx"]
        publish_heatmap = (batch_idx % cfg.heatmap_interval == 0)
        run_sweep = (batch_idx % cfg.sweep_interval == 0)

        crossing_events: List[Dict] = []
        analytics_batch: List[Dict] = []
        n_frames = 0
        n_objects = 0

        l_frame = batch_meta.frame_meta_list
        while l_frame is not None:
            try:
                frame_meta = pyds.NvDsFrameMeta.cast(l_frame.data)
            except StopIteration:
                break

            n_frames += 1
            src_id = frame_meta.source_id
            # rect_params live in the MUXER output space (nvstreammux scales
            # every source to muxer_w×muxer_h) — normalising by the original
            # source resolution would misalign the lines for any camera whose
            # native resolution differs from the muxer.
            frame_w = cfg.muxer_w
            frame_h = cfg.muxer_h
            heatmap = heatmaps.setdefault(
                src_id, HeatmapAccumulator(cfg.heatmap_rows, cfg.heatmap_cols)
            )
            stream_name = _name(src_id)

            # Lazy per-frame BGR copy — only fetched if a crossing on this frame
            # actually needs a proof image, so non-crossing frames pay nothing.
            frame_cache = {"bgr": None, "tried": False}
            # Un-sampled people seen this frame: (area, track_id, box). Harvested
            # for demographics after the loop IF the frame got mapped to BGR.
            frame_persons: List[tuple] = []

            def _frame_bgr():
                if frame_cache["bgr"] is None and not frame_cache["tried"]:
                    frame_cache["tried"] = True
                    try:
                        import cv2
                        import numpy as np
                        surf = pyds.get_nvds_buf_surface(hash(buf), frame_meta.batch_id)
                        frame_cache["bgr"] = cv2.cvtColor(
                            np.array(surf, copy=True, order="C"), cv2.COLOR_RGBA2BGR
                        )
                    except Exception as exc:  # noqa: BLE001
                        log.warning("Snapshot surface unavailable (%s) — disabling captures", exc)
                        capture_off["v"] = True
                return frame_cache["bgr"]

            l_obj = frame_meta.obj_meta_list
            while l_obj is not None:
                try:
                    obj = pyds.NvDsObjectMeta.cast(l_obj.data)
                except StopIteration:
                    break

                # Advance the cursor first so we can safely remove this node.
                l_next = l_obj.next

                obj_class = CLASS_NAMES.get(obj.class_id, f"class{obj.class_id}")
                # Live per-class confidence gate (hot-reloaded). Drop the object
                # from the frame entirely so the OSD box, counting and heatmap
                # agree. A negative confidence marks a shadow-tracked object (no
                # detection this frame) — keep it so tracks survive occlusions.
                thr = _thresholds.get(obj_class, 0.0)
                if thr > 0.0 and 0.0 <= obj.confidence < thr:
                    pyds.nvds_remove_obj_meta_from_frame(frame_meta, obj)
                    l_obj = l_next
                    continue

                n_objects += 1
                rect = obj.rect_params
                cx = rect.left + rect.width * 0.5
                cy = rect.top + rect.height * 0.5
                norm_x = min(1.0, max(0.0, cx / frame_w))
                norm_y = min(1.0, max(0.0, cy / frame_h))
                track_id = obj.object_id

                # Static-object suppression: drop persistent fixed-object false
                # positives (signs, standees) that the confidence gate can't —
                # they sit above any sane threshold or survive as shadow tracks.
                # Removing from the frame meta hides the OSD box and keeps them
                # out of heatmap/counting/face-capture; a fixed object never
                # crosses a line so counts are unaffected.
                if suppressor is not None and suppressor.update(src_id, track_id, norm_x, norm_y):
                    pyds.nvds_remove_obj_meta_from_frame(frame_meta, obj)
                    n_objects -= 1
                    l_obj = l_next
                    continue

                class_hist[obj_class] = class_hist.get(obj_class, 0) + 1

                heatmap.update(norm_x, norm_y)
                events = crossing.update(src_id, track_id, norm_x, norm_y, batch_idx, obj_class)
                registry.mark_seen(src_id, track_id, batch_idx)

                # Remember every un-sampled person in view; the largest are
                # harvested for demographics after the loop (only if the frame
                # gets mapped to BGR for a proof image, so it costs nothing).
                if (cfg.capture_faces and obj_class == "person"
                        and rect.width >= cfg.face_min_width_px
                        and (src_id, track_id) not in face_seen):
                    frame_persons.append((
                        rect.width * rect.height, track_id,
                        (rect.left, rect.top, rect.width, rect.height),
                    ))

                # Proof snapshot: capture this object's crop at the crossing frame
                # (only for cameras with capture enabled).
                if (events and not capture_off["v"] and stream_name in _capture_streams
                        and capture_store.ready(stream_name)):
                    snap = _capture_event(
                        events[0], rect, _frame_bgr(), crossing.lines_for(src_id),
                        cfg, capture_store, stream_name, track_id,
                    )
                    if snap:
                        for e in events:
                            e["snapshot"] = snap
                crossing_events.extend(events)

                if publish_heatmap:
                    analytics_batch.append({
                        "sensor_id": _name(src_id),
                        "object_id": int(track_id),
                        "bbox": {
                            "topleftx": float(rect.left),
                            "toplefty": float(rect.top),
                            "bottomrightx": float(rect.left + rect.width),
                            "bottomrighty": float(rect.top + rect.height),
                        },
                    })

                l_obj = l_next

            # ── Demographics harvest ───────────────────────────────────────────
            # If this frame was already mapped to BGR (a crossing produced a proof
            # image above), sample the largest un-sampled people in view — not just
            # whoever crossed. Each crop goes out on <prefix>/face; the backend
            # dedups per (stream, track) and only keeps tracks that yield a face,
            # so re-sending a track that never produced one is harmless. Zero extra
            # surface maps: we reuse the proof frame.
            if (frame_persons and not capture_off["v"]
                    and frame_cache["bgr"] is not None
                    and stream_name in _capture_streams):
                frame_persons.sort(key=lambda p: p[0], reverse=True)
                for _area, tid, box in frame_persons[:cfg.face_harvest_per_frame]:
                    if (src_id, tid) in face_seen:
                        continue
                    face = _capture_face_event(
                        box, frame_cache["bgr"], cfg, capture_store, stream_name, tid,
                    )
                    if not face:
                        continue
                    face_seen.add((src_id, tid))
                    if len(face_order) == face_order.maxlen:
                        face_seen.discard(face_order[0])
                    face_order.append((src_id, tid))
                    mqtt_pub.publish(
                        f"{cfg.topic_prefix}/face",
                        {"stream_id": stream_name, "track_id": int(tid), "face_crop": face},
                        qos=1,
                    )

            # NOTE: counting lines + IN/OUT tallies are drawn by the frontend as
            # a crisp SVG overlay (components/LineOverlay.jsx). We deliberately do
            # NOT also burn them into the video here — two overlapping renders of
            # the same line looked like a ghost/duplicate. nvdsosd still draws the
            # detection bounding boxes.

            try:
                l_frame = l_frame.next
            except StopIteration:
                break

        # ── Occlusion-tolerant eviction (Phase 1.2) + leak guard (1.3) ──────
        if run_sweep:
            for src_id, track_id in registry.sweep(batch_idx):
                crossing.evict(src_id, track_id)
                if suppressor is not None:
                    suppressor.evict(src_id, track_id)
            crossing.prune()
            if suppressor is not None:
                suppressor.prune()

        # ── Publish crossing events (QoS 1 — no loss) ──────────────────────
        for evt in crossing_events:
            evt["stream_name"] = _name(evt["source_id"])
            mqtt_pub.publish(f"{cfg.topic_prefix}/events/{evt['direction']}", evt, qos=1)
            log.info(
                "crossing | line=%-16s dir=%-3s class=%-10s track=%d src=%s",
                evt["line_id"], evt["direction"], evt.get("class", "?"),
                evt["track_id"], evt["stream_name"],
            )

        # ── Publish per-camera heatmap snapshots, then RESET each window ────
        if publish_heatmap:
            now = time.time()
            for src_id, heatmap in heatmaps.items():
                mqtt_pub.publish(
                    f"{cfg.topic_prefix}/heatmap",
                    {
                        "stream_id": _name(src_id),
                        "frame": batch_idx,
                        "timestamp": now,
                        "rows": heatmap.rows,
                        "cols": heatmap.cols,
                        "grid": heatmap.snapshot(),
                    },
                    qos=0,
                )
                heatmap.reset()

        # ── Publish per-object analytics payloads (direct, bypasses nvmsgbroker) ─
        if analytics_batch:
            ts = (datetime.datetime.utcnow()
                  .strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z")
            for item in analytics_batch:
                mqtt_pub.publish(
                    f"{cfg.topic_prefix}/analytics",
                    {
                        "@timestamp": ts,
                        "sensor": {"id": item["sensor_id"]},
                        "object": {
                            "id": item["object_id"],
                            "bbox": item["bbox"],
                        },
                    },
                    qos=0,
                )

        # ── Periodic throughput stats (for the evaluation chapter) ─────────
        stats.record(frames=n_frames, objects=n_objects, crossings=len(crossing_events))
        snap = stats.maybe_emit()
        if snap is not None:
            hist = " ".join(f"{k}={v}" for k, v in sorted(class_hist.items())) or "none"
            log.info(
                "stats | fps=%.1f frames=%d obj/frame=%.2f crossings=%d "
                "tracks=%d state=%d | detections: %s",
                snap["fps"], snap["frames"], snap["avg_objects_per_frame"],
                snap["crossings"], len(registry), len(crossing), hist,
            )
            class_hist.clear()

        return Gst.PadProbeReturn.OK

    return _probe


# =============================================================================
# GstRtspServer — DeepStream serves the stream; MediaMTX pulls from it.
# This avoids rtspclientsink's RTSP client-session timeout during TRT warmup.
# =============================================================================

def _build_rtsp_server() -> GstRtspServer.RTSPServer:
    """Create and attach a GstRtspServer that serves on RTSP_SERVER_PORT."""
    server = GstRtspServer.RTSPServer.new()
    server.set_service(RTSP_SERVER_PORT)
    server.attach(None)   # attach to the default GLib main context
    return server


def _add_rtsp_mount(
    server: GstRtspServer.RTSPServer,
    stream_name: str,
    launch: str,
) -> None:
    """Mount a GStreamer pipeline string at /<stream_name> on the server."""
    factory = GstRtspServer.RTSPMediaFactory.new()
    factory.set_launch(launch)
    factory.set_shared(True)   # all clients get the same live stream
    mounts = server.get_mount_points()
    mounts.add_factory(f"/{stream_name}", factory)
    log.info("RTSP server mount: rtsp://0.0.0.0:%s/%s", RTSP_SERVER_PORT, stream_name)


# =============================================================================
# Pipeline builder
# =============================================================================

def _elem(pipeline: Gst.Pipeline, factory: str, name: str) -> Gst.Element:
    el = Gst.ElementFactory.make(factory, name)
    if el is None:
        raise RuntimeError(
            f"GStreamer element '{factory}' could not be created. "
            f"Check that the DeepStream plugins are on GST_PLUGIN_PATH."
        )
    pipeline.add(el)
    return el


def _link(*elements: Gst.Element) -> None:
    for src, dst in zip(elements, elements[1:]):
        if not src.link(dst):
            raise RuntimeError(f"link failed: {src.get_name()} → {dst.get_name()}")


def _build_source_bin(
    pipeline: Gst.Pipeline, cfg: AppConfig, index: int, uri: str, mux: Gst.Element
) -> Gst.Element:
    """Wire one source (file:// or rtsp://) into mux.sink_<index> via nvurisrcbin."""
    sink_pad = mux.request_pad_simple(f"sink_{index}")
    if sink_pad is None:
        raise RuntimeError(f"Failed to request nvstreammux pad sink_{index}")

    src = _elem(pipeline, "nvurisrcbin", f"src-{index}")
    src.set_property("uri", uri)
    if not uri.startswith("rtsp"):
        src.set_property("file-loop", True)

    if uri.startswith("rtsp"):
        src.set_property("rtsp-reconnect-interval", cfg.rtsp_reconnect_interval_s)
        src.set_property("rtsp-reconnect-attempts", -1)
        src.set_property("select-rtp-protocol", 4 if cfg.rtp_protocol == "tcp" else 0)
        src.set_property("latency", cfg.rtsp_latency_ms)

    def _on_pad_added(_element, new_pad, _data) -> None:
        caps = new_pad.get_current_caps() or new_pad.query_caps(None)
        struct = caps.get_structure(0) if caps else None
        if struct is None or not struct.get_name().startswith("video"):
            return
        if not sink_pad.is_linked():
            if new_pad.link(sink_pad) != Gst.PadLinkReturn.OK:
                log.error("src-%d → mux.sink_%d link failed", index, index)
            else:
                log.debug("src-%d linked → mux.sink_%d", index, index)

    src.connect("pad-added", _on_pad_added, None)
    return src


def _build_egress_branch(
    pipeline: Gst.Pipeline,
    cfg: AppConfig,
    index: int,
    demux_pad: Gst.Pad,
    stream_name: str,
    no_rtsp: bool,
) -> None:
    """Per-source branch off nvstreamdemux: OSD overlay + RTSP egress (or fakesink)."""
    q = _elem(pipeline, "queue", f"q-out-{index}")
    q.set_property("max-size-buffers", 10)
    q.set_property("leaky", 2)   # drop oldest when full so demux never blocks tee

    if no_rtsp:
        # Skip OSD entirely — no display needed, avoids nvdsosd NVMM-map stall in WSL2
        sink = _elem(pipeline, "fakesink", f"fakesink-{index}")
        sink.set_property("sync", False)
        if demux_pad.link(q.get_static_pad("sink")) != Gst.PadLinkReturn.OK:
            raise RuntimeError(f"demux.src_{index} → q-out-{index} link failed")
        _link(q, sink)
        return

    conv = _elem(pipeline, "nvvideoconvert", f"conv-osd-{index}")
    osd = _elem(pipeline, "nvdsosd", f"osd-{index}")
    osd.set_property("process-mode", 1)   # GPU mode
    osd.set_property("display-text", 1)

    if demux_pad.link(q.get_static_pad("sink")) != Gst.PadLinkReturn.OK:
        raise RuntimeError(f"demux.src_{index} → q-out-{index} link failed")
    _link(q, conv, osd)

    # Queue between OSD and encoder — isolates the RTSP egress chain from the
    # analytics path so encoder backpressure can't stall the probe. A slightly
    # deeper buffer (limited by count only) absorbs transient encode bursts so
    # motion stays smooth instead of dropping frames (which looks like the
    # bounding box lagging the object). leaky=2 still drops the OLDEST frame if
    # it ever truly backs up, so latency can't grow unbounded.
    q_enc = _elem(pipeline, "queue", f"q-enc-{index}")
    q_enc.set_property("max-size-buffers", 12)
    q_enc.set_property("max-size-time", 0)
    q_enc.set_property("max-size-bytes", 0)
    q_enc.set_property("leaky", 2)
    _link(osd, q_enc)

    conv_enc = _elem(pipeline, "nvvideoconvert", f"conv-enc-{index}")
    encoder = _elem(pipeline, "nvv4l2h264enc", f"h264-enc-{index}")
    encoder.set_property("bitrate", cfg.enc_bitrate)
    encoder.set_property("iframeinterval", 30)    # keyframe every ~1 s at 30 fps
    # idrinterval=30 forces a real IDR with every keyframe: HLS/WebRTC clients
    # joining mid-stream decode immediately instead of showing grey corruption
    # until the next IDR arrives.  (SPS/PPS repetition is handled by
    # rtph264pay config-interval=-1 — dGPU nvv4l2h264enc has no insert-sps-pps.)
    encoder.set_property("idrinterval", 30)
    encoder.set_property("maxbitrate", cfg.enc_bitrate * 2)
    # tuning-info-id=3: low-latency preset (dGPU)
    encoder.set_property("tuning-info-id", 3)
    rtppay = _elem(pipeline, "rtph264pay", f"rtp-pay-{index}")
    rtppay.set_property("config-interval", -1)    # SPS/PPS with every keyframe
    rtppay.set_property("pt", 96)
    rtppay.set_property("mtu", 1400)

    # sync=False: fire-and-forget — don't stall on the pipeline clock.
    # The pipeline clock (live-source=1) can drift when RTSP cams reconnect;
    # a sync=True sink blocks until the clock catches up, causing visible freezes.
    rtp_port = 5000 + index
    udpsink = _elem(pipeline, "udpsink", f"udp-sink-{index}")
    udpsink.set_property("host", "127.0.0.1")
    udpsink.set_property("port", rtp_port)
    udpsink.set_property("sync", False)
    _link(q_enc, conv_enc, encoder, rtppay, udpsink)


def build_pipeline(args, cfg: AppConfig, probe_fn, capture_active: bool = False) -> tuple:
    sources: List[str] = args.source
    n = len(sources)
    stream_names = _resolve_stream_names(args.stream_name, n)
    tracker_cfg = TRACKER_TEMPLATE.format(tracker=args.tracker)
    live = any(s.startswith("rtsp") for s in sources)

    log.info("Sources : %d", n)
    for i, (s, name) in enumerate(zip(sources, stream_names)):
        egress = "disabled" if args.no_rtsp else f"rtsp://0.0.0.0:{RTSP_SERVER_PORT}/{name} → {cfg.mediamtx_host}:8554/{name}"
        log.info("  [%d] %s → %s", i, s, egress)
    log.info("Tracker : %s", tracker_cfg)

    p = Gst.Pipeline.new("night-market")

    # ── Muxer (batches all sources) ────────────────────────────────────────
    mux = _elem(p, "nvstreammux", "mux")
    mux.set_property("width", cfg.muxer_w)
    mux.set_property("height", cfg.muxer_h)
    mux.set_property("batch-size", n)
    # 50 ms: prevents 4-second freezes when RTSP cams reconnect (was 4 000 000)
    mux.set_property("batched-push-timeout", 50_000)
    mux.set_property("live-source", int(live))
    mux.set_property("nvbuf-memory-type", 0)

    for i, uri in enumerate(sources):
        _build_source_bin(p, cfg, i, uri, mux)

    # ── Inference + tracking (batched) ─────────────────────────────────────
    pgie = _elem(p, "nvinfer", "pgie")
    pgie_config = PGIE_CONFIGS[args.model]
    log.info("PGIE    : %s (%s)", args.model, pgie_config)
    pgie.set_property("config-file-path", pgie_config)
    pgie.set_property("batch-size", n)   # NOTE: engine must support max batch ≥ n
    tracker = _elem(p, "nvtracker", "tracker")
    tracker.set_property("ll-lib-file", TRACKER_LIB)
    tracker.set_property("ll-config-file", tracker_cfg)
    tracker.set_property("tracker-width", 640)
    tracker.set_property("tracker-height", 384)
    tracker.set_property("gpu-id", 0)
    q_analytics = _elem(p, "queue", "q-analytics")

    if Path(SGIE_ENGINE).exists():
        sgie = _elem(p, "nvinfer", "sgie")
        sgie.set_property("config-file-path", SGIE_CONFIG)
        _link(mux, pgie, tracker, sgie, q_analytics)
        log.info("SGIE enabled — age/gender classifier active")
    else:
        log.warning("SGIE engine not found at %s — skipping secondary classifier", SGIE_ENGINE)
        _link(mux, pgie, tracker, q_analytics)

    # ── Capture converter: RGBA in CUDA-unified memory so the probe can read
    #    pixels via pyds.get_nvds_buf_surface for proof snapshots. Only added
    #    when capture is enabled; otherwise the probe sits on q-analytics (NV12).
    tail = q_analytics
    if capture_active:
        cap_conv = _elem(p, "nvvideoconvert", "capture-conv")
        cap_conv.set_property("nvbuf-memory-type", 3)   # 3 = NVBUF_MEM_CUDA_UNIFIED (host-accessible)
        cap_caps = _elem(p, "capsfilter", "capture-caps")
        cap_caps.set_property("caps", Gst.Caps.from_string("video/x-raw(memory:NVMM), format=RGBA"))
        _link(q_analytics, cap_conv, cap_caps)
        tail = cap_caps
        log.info("Capture converter active (RGBA/unified) — crossing snapshots enabled")

    # ── Attach analytics probe to the batched buffer ───────────────────────
    src_pad = tail.get_static_pad("src")
    if src_pad is None:
        raise RuntimeError("Cannot acquire analytics-probe src pad")
    src_pad.add_probe(Gst.PadProbeType.BUFFER, probe_fn, 0)
    log.info("Analytics probe attached → %s:src (batched)", tail.get_name())

    # ── Egress: drain (--no-rtsp) or demux → per-source OSD + RTSP ─────────
    rtsp_server = None
    if args.no_rtsp:
        sink_drain = _elem(p, "fakesink", "sink-drain")
        sink_drain.set_property("sync", False)
        sink_drain.set_property("async", False)
        q_drain = _elem(p, "queue", "q-drain")
        q_drain.set_property("max-size-buffers", 10)
        q_drain.set_property("leaky", 2)
        _link(tail, q_drain, sink_drain)
    else:
        q_demux = _elem(p, "queue", "q-demux")
        demux = _elem(p, "nvstreamdemux", "demux")
        _link(tail, q_demux, demux)

        for i, name in enumerate(stream_names):
            demux_pad = demux.get_request_pad(f"src_{i}")
            if demux_pad is None:
                raise RuntimeError(f"Failed to request demux pad src_{i}")
            _build_egress_branch(p, cfg, i, demux_pad, name, no_rtsp=False)

        # Create GstRtspServer AFTER egress branches so all UDP ports are known.
        # Each factory re-reads its assigned UDP port and serves it as RTSP.
        # MediaMTX pulls from rtsp://deepstream:RTSP_SERVER_PORT/<name>.
        rtsp_server = _build_rtsp_server()
        for i, name in enumerate(stream_names):
            rtp_port = 5000 + i
            # buffer-size=4MB: at ~6 Mbps × 4 cams the default 208 kB kernel UDP
            # buffer overflows during I-frames → dropped RTP packets → smearing.
            launch = (
                f"( udpsrc address=127.0.0.1 port={rtp_port} buffer-size=4194304"
                f' caps="application/x-rtp,media=video,encoding-name=H264,clock-rate=90000"'
                f" ! rtph264depay ! h264parse config-interval=-1 ! rtph264pay name=pay0 pt=96 )"
            )
            _add_rtsp_mount(rtsp_server, name, launch)
        log.info(
            "GstRtspServer listening on :%s — MediaMTX pulls from rtsp://deepstream:%s/<stream>",
            RTSP_SERVER_PORT,
            RTSP_SERVER_PORT,
        )

    return p, rtsp_server


def _resolve_stream_names(names: List[str] | None, n: int) -> List[str]:
    names = list(names or [])
    if len(names) < n:
        names += [f"cam{i}" for i in range(len(names), n)]
    return names[:n]


# =============================================================================
# Bus handler / CLI / entry point
# =============================================================================

def _bus_cb(_bus, msg: Gst.Message, loop: GLib.MainLoop, live: bool) -> bool:
    t = msg.type
    if t == Gst.MessageType.EOS:
        # In live mode a stream EOS is handled by nvurisrcbin's reconnect logic;
        # only a file source reaching its end should stop the loop.
        if live:
            log.warning("EOS on a live pipeline — letting nvurisrcbin reconnect")
        else:
            log.info("End-of-stream received")
            loop.quit()
    elif t == Gst.MessageType.WARNING:
        err, dbg = msg.parse_warning()
        log.warning("GStreamer warning: %s [debug: %s]", err.message, dbg)
    elif t == Gst.MessageType.ERROR:
        err, dbg = msg.parse_error()
        # Live: log and keep running (one flaky camera must not kill all sources;
        # nvurisrcbin retries). File: a real error is fatal.
        if live:
            src_name = msg.src.get_name() if msg.src else ""
            log.error("GStreamer error (continuing): %s [src=%s debug: %s]",
                      err.message, src_name, dbg)
        else:
            log.error("GStreamer error: %s [debug: %s]", err.message, dbg)
            loop.quit()
    return True


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="main.py",
        description="Night Market Analytics — batched DeepStream pipeline",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument(
        "--from-backend", action="store_true",
        help="Load camera list + URIs from backend API (BACKEND_URL env). "
             "Mutually exclusive with --source.",
    )
    ap.add_argument(
        "--source", action="append", metavar="URI",
        help="Video source URI. Repeat for multiple cameras. Required when not using --from-backend.",
    )
    ap.add_argument(
        "--stream-name", action="append", metavar="NAME",
        help="RTSP egress path per source (default cam0, cam1, …). Repeat to match --source.",
    )
    ap.add_argument("--tracker", choices=["bytetrack", "nvdcf"], default="bytetrack")
    ap.add_argument("--model", choices=sorted(PGIE_CONFIGS), default="yolo26",
                    help="Primary detector: finetuned YOLO26m or RT-DETR-L")
    ap.add_argument("--no-rtsp", action="store_true",
                    help="Replace RTSP egress with fakesink (benchmarking)")
    ap.add_argument("--lines", default=LINES_CONFIG, metavar="PATH",
                    help="JSON file defining virtual lines for crossing detection")
    return ap


def _build_lines_by_source(cameras_data: list, stream_names: List[str]) -> Dict[int, list]:
    """Build {source_index → [VirtualLine]} from /cameras/active payload."""
    result: Dict[int, list] = {}
    for i, name in enumerate(stream_names):
        cam = next((c for c in cameras_data if c["name"] == name), None)
        if cam:
            result[i] = [
                VirtualLine(l["line_id"], l["x1"], l["y1"], l["x2"], l["y2"])
                for l in cam.get("lines", [])
            ]
    return result


# Default per-class thresholds used when the backend is unreachable at startup.
_DEFAULT_THRESHOLDS = {"person": 0.45, "car": 0.40, "motorcycle": 0.40}


def _fetch_settings_from_backend(backend_url: str) -> dict:
    """Fetch the pipeline settings (model + per-class thresholds). Raises on failure."""
    url = f"{backend_url.rstrip('/')}/api/settings"
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read())


def _thresholds_from_settings(settings: dict) -> Dict[str, float]:
    """Map the settings payload → {class_name: min_confidence}."""
    return {
        "person": float(settings.get("thr_person", _DEFAULT_THRESHOLDS["person"])),
        "car": float(settings.get("thr_car", _DEFAULT_THRESHOLDS["car"])),
        "motorcycle": float(settings.get("thr_motorcycle", _DEFAULT_THRESHOLDS["motorcycle"])),
    }


def _fetch_cameras_from_backend(backend_url: str) -> list:
    """Fetch enabled cameras from backend /api/cameras/active.

    Raises on failure — callers decide whether that is fatal (startup) or
    recoverable (the hot-reload poll, which must survive backend restarts;
    sys.exit inside a GLib callback segfaults the process).
    """
    url = f"{backend_url.rstrip('/')}/api/cameras/active"
    with urllib.request.urlopen(url, timeout=10) as resp:
        cameras = json.loads(resp.read())
    log.debug("Loaded %d camera(s) from backend", len(cameras))
    return cameras


def main() -> None:
    args = _build_parser().parse_args()
    cfg = AppConfig.from_env()

    Gst.init(None)
    log.info("GStreamer initialised (%s)", Gst.version_string())

    # ── Resolve sources: --from-backend or explicit --source args ─────────
    # thresholds: per-class confidence gate enforced live in the probe. Empty in
    # --source/CLI mode (rely on the nvinfer config); populated from the backend
    # Settings page in --from-backend mode and hot-reloaded by the poller.
    thresholds: Dict[str, float] = {}
    if args.from_backend:
        try:
            cameras_data = _fetch_cameras_from_backend(cfg.backend_url)
        except Exception as exc:  # noqa: BLE001
            log.error("Failed to fetch cameras from backend: %s", exc)
            sys.exit(1)
        log.info("Loaded %d camera(s) from backend", len(cameras_data))
        if not cameras_data:
            log.error("Backend returned no active cameras — add cameras via the UI first")
            sys.exit(1)
        args.source = [c["uri"] for c in cameras_data]
        args.stream_name = [c["name"] for c in cameras_data]

        # Pipeline settings (model + thresholds). Non-fatal: fall back to the
        # --model arg and default thresholds if the backend has none yet.
        try:
            settings = _fetch_settings_from_backend(cfg.backend_url)
            if settings.get("model") in PGIE_CONFIGS:
                args.model = settings["model"]
            thresholds = _thresholds_from_settings(settings)
        except Exception as exc:  # noqa: BLE001
            log.warning("Settings fetch failed (%s) — using model=%s, default thresholds",
                        exc, args.model)
            thresholds = dict(_DEFAULT_THRESHOLDS)
        log.info("Settings: model=%s thresholds=%s", args.model, thresholds)
    elif not args.source:
        log.error("Either --from-backend or at least one --source is required")
        sys.exit(1)

    stream_names = _resolve_stream_names(getattr(args, "stream_name", None), len(args.source))
    heatmaps: Dict[int, HeatmapAccumulator] = {}
    if args.from_backend:
        initial_map = _build_lines_by_source(cameras_data, stream_names)
        crossing = LineCrossingTracker(max_state=cfg.max_track_state, lines_by_source=initial_map,
                                       cooldown_s=cfg.crossing_cooldown_s)
    else:
        lines = load_lines(args.lines)
        crossing = LineCrossingTracker(lines, max_state=cfg.max_track_state,
                                       cooldown_s=cfg.crossing_cooldown_s)
    registry = TrackRegistry(grace_frames=cfg.evict_grace_frames)
    stats = StatsCollector(interval_s=cfg.stats_interval_s)
    suppressor = (
        StaticTrackSuppressor(radius=cfg.static_radius, min_seconds=cfg.static_seconds)
        if cfg.static_suppress else None
    )

    mqtt_pub = MQTTPublisher(cfg.mqtt_host, cfg.mqtt_port)
    mqtt_pub.connect()

    # Per-camera proof capture: only cameras with capture=true store snapshots.
    # In --source mode (no backend) every camera captures by default.
    capture_streams: set = set()
    if args.from_backend:
        capture_streams = {c["name"] for c in cameras_data if c.get("capture", True)}
    else:
        capture_streams = set(stream_names)

    capture_store = None
    capture_active = cfg.capture_enabled and bool(capture_streams)
    if capture_active:
        capture_store = CaptureStore(
            cfg.capture_dir,
            max_per_cam=cfg.capture_max_per_cam,
            min_interval_s=cfg.capture_min_interval_s,
        )
        log.info("Crossing snapshots → %s for %s (≤%d/cam, ≥%.2fs apart)",
                 cfg.capture_dir, sorted(capture_streams),
                 cfg.capture_max_per_cam, cfg.capture_min_interval_s)
    elif cfg.capture_enabled:
        log.info("Crossing snapshots disabled — no camera has capture enabled")

    probe_fn = make_analytics_probe(
        cfg, mqtt_pub, heatmaps, crossing, registry, stats, suppressor, stream_names,
        capture_store, capture_streams, thresholds,
    )

    try:
        pipeline, rtsp_server = build_pipeline(args, cfg, probe_fn, capture_active)
    except RuntimeError as exc:
        log.error("Pipeline build failed: %s", exc)
        mqtt_pub.disconnect()
        sys.exit(1)

    live = any(s.startswith("rtsp") for s in args.source)
    loop = GLib.MainLoop()
    bus = pipeline.get_bus()
    bus.add_signal_watch()
    bus.connect("message", _bus_cb, loop, live)

    def _shutdown(signum, _frame) -> None:
        log.info("Signal %d received — shutting down…", signum)
        pipeline.set_state(Gst.State.NULL)
        loop.quit()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    ret = pipeline.set_state(Gst.State.PLAYING)
    if ret == Gst.StateChangeReturn.FAILURE:
        log.error("Pipeline failed to enter PLAYING state")
        pipeline.set_state(Gst.State.NULL)
        mqtt_pub.disconnect()
        sys.exit(1)

    if ret == Gst.StateChangeReturn.ASYNC:
        log.info("Pipeline state change ASYNC — waiting up to 60s for PLAYING…")
        t_wait0 = time.time()
        ret2, _state, _pending = pipeline.get_state(60 * Gst.SECOND)
        log.info("Async state change completed in %.2fs (result=%s)", time.time() - t_wait0, ret2)

    log.info("Pipeline PLAYING | sources=%d tracker=%s", len(args.source), args.tracker)

    # ── Hot-reload: poll /cameras/active for line changes every N seconds ───
    if args.from_backend:
        _last_lines_hash: dict = {"h": None}

        def _poll_lines() -> bool:
            try:
                cameras_data = _fetch_cameras_from_backend(cfg.backend_url)
                new_map = _build_lines_by_source(cameras_data, stream_names)
                h = str({k: [(l.line_id, l.p1, l.p2) for l in v] for k, v in new_map.items()})
                if h != _last_lines_hash["h"]:
                    crossing.set_lines(new_map)
                    _last_lines_hash["h"] = h
                    log.info("Lines hot-reloaded: %s", {k: [l.line_id for l in v] for k, v in new_map.items()})
                # Per-camera capture toggle hot-reload (mutate the set in place so
                # the probe closure sees it). Adding the converter for a camera
                # that started with capture off still needs a restart.
                new_cap = {c["name"] for c in cameras_data if c.get("capture", True)}
                if new_cap != capture_streams:
                    capture_streams.clear()
                    capture_streams.update(new_cap)
                    log.info("Capture cameras hot-reloaded: %s", sorted(capture_streams))

                # Settings: thresholds hot-reload in place; a model change can't
                # hot-swap a live TensorRT engine, so quit the loop cleanly and
                # let run_edge.sh relaunch with the new model (re-read at startup).
                settings = _fetch_settings_from_backend(cfg.backend_url)
                new_thr = _thresholds_from_settings(settings)
                if new_thr != thresholds:
                    thresholds.clear()
                    thresholds.update(new_thr)
                    log.info("Thresholds hot-reloaded: %s", thresholds)
                new_model = settings.get("model")
                if new_model in PGIE_CONFIGS and new_model != args.model:
                    log.info("Model change %s → %s — reloading pipeline (TRT engine swap)",
                             args.model, new_model)
                    loop.quit()
                    return False  # stop this timer; process exits → run_edge relaunch
            except Exception as exc:
                log.warning("Lines poll failed: %s", exc)
            return True  # keep GLib timer running

        GLib.timeout_add_seconds(cfg.lines_poll_interval_s, _poll_lines)
        log.info("Line hot-reload polling every %ds", cfg.lines_poll_interval_s)

    try:
        loop.run()
    finally:
        pipeline.set_state(Gst.State.NULL)
        mqtt_pub.disconnect()
        log.info("Pipeline stopped cleanly.")


if __name__ == "__main__":
    main()
