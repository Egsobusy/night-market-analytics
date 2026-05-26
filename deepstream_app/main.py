#!/usr/bin/env python3
"""
Night Market Analytics — DeepStream Primary Pipeline
=====================================================
Runs YOLO26 detection + ByteTrack/NvDCF tracking on a video source and
attaches a GStreamer pad probe on the nvdsosd sink pad to compute:

  • Line-crossing IN/OUT counts per user-defined virtual line
  • 2-D crowd density heatmap matrix (published every N frames)

Telemetry is forwarded to Mosquitto via two channels:
  1. nvmsgbroker  — per-object position/class/track-id (DeepStream schema)
  2. paho-mqtt    — analytics events (line-crossing, heatmap snapshots)

Usage
-----
  python3 main.py --source file:///data/videos/sample.mp4
  python3 main.py --source rtsp://cam-host/stream --tracker nvdcf
  python3 main.py --source file:///data/videos/sample.mp4 --no-rtsp
  python3 main.py --help
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import paho.mqtt.client as mqtt

import gi
gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402

import pyds  # noqa: E402  (DeepStream Python bindings — pre-installed in container)

# ─────────────────────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s [%(levelname)-8s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("ds-main")

# ─────────────────────────────────────────────────────────────────────────────
# Paths  (all relative to this file → /app inside the container)
# ─────────────────────────────────────────────────────────────────────────────
APP_DIR = Path(__file__).resolve().parent

PGIE_CONFIG      = str(APP_DIR / "config_infer_primary.txt")
SGIE_CONFIG      = str(APP_DIR / "sgie_config.txt")
TRACKER_TEMPLATE = str(APP_DIR / "tracker_configs" / "config_tracker_{tracker}.yml")
LINES_CONFIG     = str(APP_DIR / "config_lines.json")
MSGCONV_CONFIG   = str(APP_DIR / "msgconv_config.txt")

DS_LIB           = "/opt/nvidia/deepstream/deepstream/lib"
TRACKER_LIB      = f"{DS_LIB}/libnvds_nvmultiobjecttracker.so"
MQTT_PROTO_LIB   = f"{DS_LIB}/libnvds_mqtt_proto.so"

# ─────────────────────────────────────────────────────────────────────────────
# Runtime defaults  (overridable via environment variables in docker-compose)
# ─────────────────────────────────────────────────────────────────────────────
MQTT_HOST  = os.environ.get("MQTT_BROKER_HOST",   "mosquitto")
MQTT_PORT  = int(os.environ.get("MQTT_BROKER_PORT", "1883"))
MTX_HOST   = os.environ.get("MEDIAMTX_RTSP_HOST",  "mediamtx")

# Muxer / network input dimensions
MUXER_W = 1920
MUXER_H = 1088   # nearest stride-32 multiple ≥ 1080

# Heatmap grid resolution
HEATMAP_ROWS     = 36    # 1080 / 30
HEATMAP_COLS     = 64    # 1920 / 30
HEATMAP_INTERVAL = 30    # publish once every N frames (~1 s at 30 fps)


# =============================================================================
# MQTT publisher
# =============================================================================

class MQTTPublisher:
    """Non-blocking paho-mqtt wrapper for analytics telemetry."""

    def __init__(self, host: str, port: int) -> None:
        self._client = mqtt.Client(client_id="deepstream-analytics", clean_session=True)
        self._client.on_connect    = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._host = host
        self._port = port
        self._ready = False

    # ── Lifecycle ────────────────────────────────────────────────────────────
    def connect(self) -> None:
        try:
            self._client.connect_async(self._host, self._port, keepalive=60)
            self._client.loop_start()
        except Exception as exc:
            log.warning("MQTT connect failed (%s) — will retry automatically", exc)

    def disconnect(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    # ── Callbacks ────────────────────────────────────────────────────────────
    def _on_connect(self, client, userdata, flags, rc: int) -> None:
        self._ready = rc == 0
        if self._ready:
            log.info("MQTT connected  →  %s:%d", self._host, self._port)
        else:
            log.warning("MQTT connection refused (rc=%d)", rc)

    def _on_disconnect(self, client, userdata, rc: int) -> None:
        self._ready = False
        if rc != 0:
            log.warning("MQTT unexpected disconnect (rc=%d) — reconnecting…", rc)

    # ── Publish ──────────────────────────────────────────────────────────────
    def publish(self, topic: str, payload: dict, qos: int = 0) -> None:
        if not self._ready:
            return
        try:
            self._client.publish(topic, json.dumps(payload, separators=(",", ":")), qos=qos)
        except Exception as exc:
            log.debug("MQTT publish error on '%s': %s", topic, exc)


# =============================================================================
# Heatmap accumulator
# =============================================================================

class HeatmapAccumulator:
    """
    Maintains a 2-D density grid of tracked-object centroid positions.

    Coordinates are normalised to [0.0, 1.0] before accumulation so the
    matrix is independent of source resolution.
    """

    def __init__(self, rows: int = HEATMAP_ROWS, cols: int = HEATMAP_COLS) -> None:
        self.rows  = rows
        self.cols  = cols
        self._grid = np.zeros((rows, cols), dtype=np.int32)

    def update(self, norm_x: float, norm_y: float) -> None:
        col = min(int(norm_x * self.cols), self.cols - 1)
        row = min(int(norm_y * self.rows), self.rows - 1)
        self._grid[row, col] += 1

    def snapshot(self) -> List[List[int]]:
        """Return current grid as a plain Python list (JSON-serialisable)."""
        return self._grid.tolist()

    def reset(self) -> None:
        self._grid[:] = 0


# =============================================================================
# Virtual line and crossing tracker
# =============================================================================

class VirtualLine:
    """
    A directed line segment defined in normalised frame coordinates [0,1]×[0,1].

    Direction convention:
      Cross-product sign > 0  →  object is on the LEFT  side of the line (P1→P2).
      A sign change from − to + is counted as 'in'.
      A sign change from + to − is counted as 'out'.
    """

    __slots__ = ("line_id", "p1", "p2")

    def __init__(self, line_id: str,
                 x1: float, y1: float,
                 x2: float, y2: float) -> None:
        self.line_id = line_id
        self.p1      = (x1, y1)
        self.p2      = (x2, y2)

    def side(self, x: float, y: float) -> float:
        """
        Signed scalar triple product (z-component of cross product).
        Returns a non-zero float; sign encodes which side of the line the
        point (x, y) lies on.
        """
        return (
            (self.p2[0] - self.p1[0]) * (y       - self.p1[1])
          - (self.p2[1] - self.p1[1]) * (x       - self.p1[0])
        )


class LineCrossingTracker:
    """
    Emits crossing events when a tracked object's centroid crosses a virtual line.

    State: one sign value per (source_id, track_id, line_id) triple, updated
    every probe invocation.  The state dict grows monotonically during a
    session; call evict() when a track is deleted to bound memory usage.
    """

    def __init__(self, lines: List[VirtualLine]) -> None:
        self.lines  = lines
        # key: (source_id, track_id, line_id)  →  last signed side value
        self._state: Dict[Tuple[int, int, str], float] = {}

    def update(
        self,
        source_id: int,
        track_id:  int,
        norm_x:    float,
        norm_y:    float,
    ) -> List[Dict]:
        """
        Returns a (possibly empty) list of crossing event dicts:
          { line_id, direction, track_id, source_id, timestamp }
        """
        events = []
        for line in self.lines:
            current = line.side(norm_x, norm_y)
            key     = (source_id, track_id, line.line_id)

            prev = self._state.get(key)
            if prev is not None and prev != 0.0 and current != 0.0:
                if prev * current < 0:                         # sign changed
                    events.append({
                        "line_id":   line.line_id,
                        "direction": "in"  if current > 0 else "out",
                        "track_id":  int(track_id),
                        "source_id": int(source_id),
                        "timestamp": time.time(),
                    })

            self._state[key] = current
        return events

    def evict(self, source_id: int, track_id: int) -> None:
        """Free state for a track that has left the scene."""
        for line in self.lines:
            self._state.pop((source_id, track_id, line.line_id), None)


# =============================================================================
# Load virtual lines from config_lines.json
# =============================================================================

def load_lines(path: str) -> List[VirtualLine]:
    try:
        raw   = json.loads(Path(path).read_text())
        lines = [VirtualLine(**d) for d in raw.get("lines", [])]
        log.info("Loaded %d virtual line(s) from %s", len(lines), path)
        return lines
    except FileNotFoundError:
        log.warning("Lines config not found at %s — falling back to horizontal centre-line", path)
        return [VirtualLine("default", 0.0, 0.5, 1.0, 0.5)]
    except Exception as exc:
        log.error("Failed to parse lines config: %s", exc)
        return []


# =============================================================================
# GStreamer pad probe  (runs on every buffer at the nvdsosd sink)
# =============================================================================

def make_osd_probe(
    mqtt_pub: MQTTPublisher,
    heatmap:  HeatmapAccumulator,
    crossing: LineCrossingTracker,
):
    """
    Factory that returns a GStreamer BUFFER pad-probe callback.

    By the time the buffer reaches the nvdsosd sink pad, NvDsBatchMeta is
    fully populated with:
      • rect_params      — bounding box in source pixel coords
      • object_id        — persistent ByteTrack / NvDCF track ID
      • obj_label        — class name from labelfile
      • classifier_meta  — SGIE age/gender attributes
    """

    _frame_idx   = [0]        # mutable counter inside closure
    _active_ids: Dict[Tuple[int, int], bool] = {}   # (source_id, track_id)

    def _probe(pad, info, user_data) -> Gst.PadProbeReturn:
        buf = info.get_buffer()
        if not buf:
            return Gst.PadProbeReturn.OK

        batch_meta = pyds.gst_buffer_get_nvds_batch_meta(hash(buf))
        if not batch_meta:
            return Gst.PadProbeReturn.OK

        _frame_idx[0] += 1
        should_publish_heatmap = (_frame_idx[0] % HEATMAP_INTERVAL == 0)
        crossing_events: List[Dict] = []

        # ── Iterate frames in the batch ────────────────────────────────────
        l_frame = batch_meta.frame_meta_list
        while l_frame is not None:
            try:
                frame_meta: pyds.NvDsFrameMeta = pyds.NvDsFrameMeta.cast(l_frame.data)
            except StopIteration:
                break

            src_id  = frame_meta.source_id
            frame_w = frame_meta.source_frame_width  or MUXER_W
            frame_h = frame_meta.source_frame_height or MUXER_H

            seen_this_frame: set = set()

            # ── Iterate objects in this frame ──────────────────────────────
            l_obj = frame_meta.obj_meta_list
            while l_obj is not None:
                try:
                    obj: pyds.NvDsObjectMeta = pyds.NvDsObjectMeta.cast(l_obj.data)
                except StopIteration:
                    break

                rect     = obj.rect_params
                cx_px    = rect.left + rect.width  * 0.5
                cy_px    = rect.top  + rect.height * 0.5
                norm_x   = max(0.0, min(1.0, cx_px / frame_w))
                norm_y   = max(0.0, min(1.0, cy_px / frame_h))
                track_id = obj.object_id
                key      = (src_id, track_id)

                # ── Heatmap ────────────────────────────────────────────────
                heatmap.update(norm_x, norm_y)

                # ── Line crossing ──────────────────────────────────────────
                events = crossing.update(src_id, track_id, norm_x, norm_y)
                crossing_events.extend(events)

                # Mark as active and seen
                _active_ids[key] = True
                seen_this_frame.add(key)

                try:
                    l_obj = l_obj.next
                except StopIteration:
                    break

            # Evict tracks that disappeared from this frame
            vanished = [k for k in list(_active_ids) if k[0] == src_id and k not in seen_this_frame]
            for k in vanished:
                crossing.evict(k[0], k[1])
                del _active_ids[k]

            try:
                l_frame = l_frame.next
            except StopIteration:
                break

        # ── Publish line-crossing events  (QoS 1 — no loss) ──────────────
        for evt in crossing_events:
            topic = f"night-market/events/{evt['direction']}"
            mqtt_pub.publish(topic, evt, qos=1)
            log.info(
                "crossing | line=%-20s dir=%-3s track=%d src=%d",
                evt["line_id"], evt["direction"], evt["track_id"], evt["source_id"],
            )

        # ── Publish heatmap snapshot  (QoS 0 — best-effort, high frequency) -
        if should_publish_heatmap:
            mqtt_pub.publish(
                "night-market/heatmap",
                {
                    "frame":     _frame_idx[0],
                    "timestamp": time.time(),
                    "rows":      heatmap.rows,
                    "cols":      heatmap.cols,
                    "grid":      heatmap.snapshot(),
                },
                qos=0,
            )
            log.debug("Heatmap published (frame %d)", _frame_idx[0])

        return Gst.PadProbeReturn.OK

    return _probe


# =============================================================================
# Pipeline builder
# =============================================================================

def _elem(pipeline: Gst.Pipeline, factory: str, name: str) -> Gst.Element:
    """Create, add to pipeline, and return a GStreamer element."""
    el = Gst.ElementFactory.make(factory, name)
    if el is None:
        raise RuntimeError(
            f"GStreamer element '{factory}' could not be created. "
            f"Check that the DeepStream plugins are on GST_PLUGIN_PATH."
        )
    pipeline.add(el)
    return el


def _link(*elements: Gst.Element) -> None:
    """Link a sequence of elements; raise on failure."""
    for src, dst in zip(elements, elements[1:]):
        if not src.link(dst):
            raise RuntimeError(
                f"GStreamer link failed: {src.get_name()} → {dst.get_name()}"
            )


def build_pipeline(
    args,
    mqtt_pub: MQTTPublisher,
    heatmap:  HeatmapAccumulator,
    crossing: LineCrossingTracker,
) -> Gst.Pipeline:

    tracker_cfg = TRACKER_TEMPLATE.format(tracker=args.tracker)
    log.info("Tracker : %s", tracker_cfg)
    log.info("Source  : %s", args.source)
    log.info("RTSP out: %s",
             f"rtsp://{MTX_HOST}:8554/{args.stream_name}" if not args.no_rtsp else "disabled")

    p = Gst.Pipeline.new("night-market")

    # ── Source (handles both file:// and rtsp://) ─────────────────────────
    source = _elem(p, "uridecodebin", "src")
    source.set_property("uri", args.source)

    # ── Stream muxer ──────────────────────────────────────────────────────
    mux = _elem(p, "nvstreammux", "mux")
    mux.set_property("width",                MUXER_W)
    mux.set_property("height",               MUXER_H)
    mux.set_property("batch-size",           1)
    mux.set_property("batched-push-timeout", 4_000_000)
    mux.set_property("live-source",          int(args.source.startswith("rtsp")))
    mux.set_property("nvbuf-memory-type",    0)

    # Connect decoded pads to muxer sink_0 via pad-added signal
    def _on_pad_added(element: Gst.Element, new_pad: Gst.Pad) -> None:
        caps   = new_pad.get_current_caps() or new_pad.query_caps(None)
        struct = caps.get_structure(0) if caps else None
        if struct is None or not struct.get_name().startswith("video"):
            return
        sink = mux.get_request_pad("sink_0")
        if sink and not sink.is_linked():
            rc = new_pad.link(sink)
            if rc != Gst.PadLinkReturn.OK:
                log.error("uridecodebin → nvstreammux link failed (rc=%s)", rc)
            else:
                log.debug("Source pad linked → mux sink_0")

    source.connect("pad-added", _on_pad_added)

    # ── Inference + tracking chain ────────────────────────────────────────
    pgie = _elem(p, "nvinfer",                  "pgie")
    pgie.set_property("config-file-path",       PGIE_CONFIG)

    # GStreamer element name is "nvtracker"; it loads the low-level
    # libnvds_nvmultiobjecttracker.so via the ll-lib-file property.
    tracker = _elem(p, "nvtracker",             "tracker")
    tracker.set_property("ll-lib-file",         TRACKER_LIB)
    tracker.set_property("ll-config-file",      tracker_cfg)
    tracker.set_property("tracker-width",       640)
    tracker.set_property("tracker-height",      384)
    tracker.set_property("gpu-id",              0)

    sgie = _elem(p, "nvinfer",                  "sgie")
    sgie.set_property("config-file-path",       SGIE_CONFIG)

    # ── OSD (colour-convert → draw boxes/labels) ──────────────────────────
    nvconv_osd = _elem(p, "nvvideoconvert",     "conv-osd")
    osd        = _elem(p, "nvdsosd",            "osd")
    osd.set_property("process-mode", 0)   # CPU OSD — reliable across all platforms
    osd.set_property("display-text", 1)

    # ── Output tee (splits OSD output to RTSP and message-broker branches) -
    tee = _elem(p, "tee", "output-tee")

    # ── Branch A: RTSP output to MediaMTX ────────────────────────────────
    q_rtsp = _elem(p, "queue",             "q-rtsp")
    q_rtsp.set_property("max-size-buffers", 3)

    if not args.no_rtsp:
        nvconv_enc = _elem(p, "nvvideoconvert", "conv-enc")
        encoder    = _elem(p, "nvv4l2h264enc",  "h264-enc")
        encoder.set_property("bitrate",         4_000_000)
        encoder.set_property("preset-level",    1)          # high-performance
        encoder.set_property("insert-sps-pps",  1)
        rtppay     = _elem(p, "rtph264pay",     "rtp-pay")
        rtppay.set_property("config-interval",  1)
        rtppay.set_property("pt",               96)
        rtspsink   = _elem(p, "rtspclientsink", "rtsp-sink")
        rtspsink.set_property("location",
            f"rtsp://{MTX_HOST}:8554/{args.stream_name}")
        rtspsink.set_property("protocols",      4)          # 4 = GST_RTSP_LOWER_TRANS_TCP
        rtspsink.set_property("latency",        0)
        rtsp_chain = (nvconv_enc, encoder, rtppay, rtspsink)
    else:
        fake_video = _elem(p, "fakesink", "fake-video")
        fake_video.set_property("sync", False)
        rtsp_chain = (fake_video,)

    # ── Branch B: nvmsgbroker → Mosquitto  (per-object metadata) ─────────
    q_msg     = _elem(p, "queue",         "q-msg")
    q_msg.set_property("max-size-buffers", 10)
    msgconv   = _elem(p, "nvmsgconv",     "msgconv")
    msgconv.set_property("config",         MSGCONV_CONFIG)
    msgconv.set_property("payload-type",   0)   # 0 = PAYLOAD_DEEPSTREAM_MINIMAL
    msgbroker = _elem(p, "nvmsgbroker",   "msgbroker")
    msgbroker.set_property("proto-lib",    MQTT_PROTO_LIB)
    msgbroker.set_property("conn-str",     f"{MQTT_HOST};{MQTT_PORT}")
    msgbroker.set_property("topic",        "night-market/analytics")
    msgbroker.set_property("sync",         False)
    fakesink  = _elem(p, "fakesink",      "fake-msg")
    fakesink.set_property("sync",          False)

    # ── Link: mux → pgie → tracker → sgie → conv → osd → tee ────────────
    _link(mux, pgie, tracker, sgie, nvconv_osd, osd, tee)

    # ── Link: tee → Branch A ──────────────────────────────────────────────
    tee_pad_a = tee.get_request_pad("src_%u")
    sink_a    = q_rtsp.get_static_pad("sink")
    if tee_pad_a.link(sink_a) != Gst.PadLinkReturn.OK:
        raise RuntimeError("tee → q-rtsp link failed")
    _link(q_rtsp, *rtsp_chain)

    # ── Link: tee → Branch B ──────────────────────────────────────────────
    tee_pad_b = tee.get_request_pad("src_%u")
    sink_b    = q_msg.get_static_pad("sink")
    if tee_pad_b.link(sink_b) != Gst.PadLinkReturn.OK:
        raise RuntimeError("tee → q-msg link failed")
    _link(q_msg, msgconv, msgbroker, fakesink)

    # ── Attach pad probe to nvdsosd sink ──────────────────────────────────
    osd_sink = osd.get_static_pad("sink")
    if osd_sink is None:
        raise RuntimeError("Cannot acquire nvdsosd sink pad")
    probe_fn = make_osd_probe(mqtt_pub, heatmap, crossing)
    osd_sink.add_probe(Gst.PadProbeType.BUFFER, probe_fn, 0)
    log.info("Pad probe attached → nvdsosd:sink")

    return p


# =============================================================================
# GStreamer bus handler
# =============================================================================

def _bus_cb(bus: Gst.Bus, msg: Gst.Message, loop: GLib.MainLoop) -> bool:
    t = msg.type
    if t == Gst.MessageType.EOS:
        log.info("End-of-stream received")
        loop.quit()
    elif t == Gst.MessageType.WARNING:
        err, dbg = msg.parse_warning()
        log.warning("GStreamer warning: %s  [debug: %s]", err.message, dbg)
    elif t == Gst.MessageType.ERROR:
        err, dbg = msg.parse_error()
        log.error("GStreamer error: %s  [debug: %s]", err.message, dbg)
        loop.quit()
    elif t == Gst.MessageType.STATE_CHANGED:
        if msg.src.get_name() == "night-market":
            _, new, _ = msg.parse_state_changed()
            log.debug("Pipeline state → %s", new.value_nick)
    return True


# =============================================================================
# CLI
# =============================================================================

def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="main.py",
        description="Night Market Analytics — DeepStream pipeline",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument(
        "--source", required=True,
        metavar="URI",
        help="Video source URI.  Examples:\n"
             "  file:///data/videos/sample.mp4\n"
             "  rtsp://192.168.1.10:554/stream",
    )
    ap.add_argument(
        "--tracker",
        choices=["bytetrack", "nvdcf"],
        default="bytetrack",
        help="Tracker algorithm (maps to tracker_configs/config_tracker_<name>.yml)",
    )
    ap.add_argument(
        "--stream-name",
        default="cam0",
        metavar="NAME",
        help="RTSP path published to MediaMTX: rtsp://<mediamtx>:8554/<NAME>",
    )
    ap.add_argument(
        "--no-rtsp",
        action="store_true",
        help="Disable RTSP output (use fakesink instead — useful for benchmarking)",
    )
    ap.add_argument(
        "--lines",
        default=LINES_CONFIG,
        metavar="PATH",
        help="JSON file defining virtual lines for crossing detection",
    )
    return ap


# =============================================================================
# Entry point
# =============================================================================

def main() -> None:
    args = _build_parser().parse_args()

    Gst.init(None)
    log.info("GStreamer initialised  (%s)", Gst.version_string())

    # ── Analytics state ───────────────────────────────────────────────────
    lines    = load_lines(args.lines)
    heatmap  = HeatmapAccumulator()
    crossing = LineCrossingTracker(lines)

    # ── MQTT (paho) for analytics telemetry ───────────────────────────────
    mqtt_pub = MQTTPublisher(MQTT_HOST, MQTT_PORT)
    mqtt_pub.connect()

    # ── Build + start pipeline ────────────────────────────────────────────
    try:
        pipeline = build_pipeline(args, mqtt_pub, heatmap, crossing)
    except RuntimeError as exc:
        log.error("Pipeline build failed: %s", exc)
        mqtt_pub.disconnect()
        sys.exit(1)

    loop = GLib.MainLoop()
    bus  = pipeline.get_bus()
    bus.add_signal_watch()
    bus.connect("message", _bus_cb, loop)

    # ── Graceful shutdown on SIGINT / SIGTERM ─────────────────────────────
    def _shutdown(signum, _frame) -> None:
        log.info("Signal %d received — shutting down…", signum)
        pipeline.set_state(Gst.State.NULL)
        loop.quit()

    signal.signal(signal.SIGINT,  _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    ret = pipeline.set_state(Gst.State.PLAYING)
    if ret == Gst.StateChangeReturn.FAILURE:
        log.error("Pipeline failed to enter PLAYING state")
        pipeline.set_state(Gst.State.NULL)
        mqtt_pub.disconnect()
        sys.exit(1)

    log.info(
        "Pipeline PLAYING  |  source=%s  tracker=%s  stream=%s",
        args.source, args.tracker,
        "disabled" if args.no_rtsp else f"rtsp://{MTX_HOST}:8554/{args.stream_name}",
    )

    try:
        loop.run()
    finally:
        pipeline.set_state(Gst.State.NULL)
        mqtt_pub.disconnect()
        log.info("Pipeline stopped cleanly.")


if __name__ == "__main__":
    main()
