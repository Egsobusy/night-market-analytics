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
from pathlib import Path
from typing import Dict, List

import paho.mqtt.client as mqtt

import gi
gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstRtspServer  # noqa: E402

import pyds  # noqa: E402

from analytics import (  # noqa: E402
    HeatmapAccumulator,
    LineCrossingTracker,
    StatsCollector,
    TrackRegistry,
    load_lines,
)
from config import AppConfig  # noqa: E402

logging.basicConfig(
    format="%(asctime)s [%(levelname)-8s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("ds-main")

# ── Paths (relative to this file → /app inside the container) ────────────────
APP_DIR = Path(__file__).resolve().parent
PGIE_CONFIG = str(APP_DIR / "config_infer_primary.txt")
SGIE_CONFIG = str(APP_DIR / "sgie_config.txt")
TRACKER_TEMPLATE = str(APP_DIR / "tracker_configs" / "config_tracker_{tracker}.yml")
LINES_CONFIG = str(APP_DIR / "config_lines.json")
DS_LIB = "/opt/nvidia/deepstream/deepstream/lib"
TRACKER_LIB = f"{DS_LIB}/libnvds_nvmultiobjecttracker.so"
SGIE_ENGINE = "/app/models/sgie/model.engine"
RTSP_SERVER_PORT = "8556"  # DeepStream-internal RTSP server; MediaMTX pulls from here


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
# GStreamer pad probe — reads batched metadata, drives analytics
# =============================================================================

def make_analytics_probe(
    cfg: AppConfig,
    mqtt_pub: MQTTPublisher,
    heatmap: HeatmapAccumulator,
    crossing: LineCrossingTracker,
    registry: TrackRegistry,
    stats: StatsCollector,
):
    """Factory → BUFFER pad-probe callback attached to the batched buffer."""

    state = {"batch_idx": 0}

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
            frame_w = frame_meta.source_frame_width or cfg.muxer_w
            frame_h = frame_meta.source_frame_height or cfg.muxer_h

            l_obj = frame_meta.obj_meta_list
            while l_obj is not None:
                try:
                    obj = pyds.NvDsObjectMeta.cast(l_obj.data)
                except StopIteration:
                    break

                n_objects += 1
                rect = obj.rect_params
                cx = rect.left + rect.width * 0.5
                cy = rect.top + rect.height * 0.5
                norm_x = min(1.0, max(0.0, cx / frame_w))
                norm_y = min(1.0, max(0.0, cy / frame_h))
                track_id = obj.object_id

                heatmap.update(norm_x, norm_y)
                crossing_events.extend(
                    crossing.update(src_id, track_id, norm_x, norm_y, batch_idx)
                )
                registry.mark_seen(src_id, track_id, batch_idx)

                if publish_heatmap:
                    analytics_batch.append({
                        "sensor_id": f"src_{src_id}",
                        "object_id": int(track_id),
                        "bbox": {
                            "topleftx": float(rect.left),
                            "toplefty": float(rect.top),
                            "bottomrightx": float(rect.left + rect.width),
                            "bottomrighty": float(rect.top + rect.height),
                        },
                    })

                try:
                    l_obj = l_obj.next
                except StopIteration:
                    break

            try:
                l_frame = l_frame.next
            except StopIteration:
                break

        # ── Occlusion-tolerant eviction (Phase 1.2) + leak guard (1.3) ──────
        if run_sweep:
            for src_id, track_id in registry.sweep(batch_idx):
                crossing.evict(src_id, track_id)
            crossing.prune()

        # ── Publish crossing events (QoS 1 — no loss) ──────────────────────
        for evt in crossing_events:
            mqtt_pub.publish(f"{cfg.topic_prefix}/events/{evt['direction']}", evt, qos=1)
            log.info(
                "crossing | line=%-16s dir=%-3s track=%d src=%d",
                evt["line_id"], evt["direction"], evt["track_id"], evt["source_id"],
            )

        # ── Publish heatmap snapshot, then RESET the window (Phase 1.1) ─────
        if publish_heatmap:
            mqtt_pub.publish(
                f"{cfg.topic_prefix}/heatmap",
                {
                    "frame": batch_idx,
                    "timestamp": time.time(),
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
            log.info(
                "stats | fps=%.1f frames=%d obj/frame=%.2f crossings=%d "
                "tracks=%d state=%d",
                snap["fps"], snap["frames"], snap["avg_objects_per_frame"],
                snap["crossings"], len(registry), len(crossing),
            )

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

    # Leaky queue between OSD and encoder — isolates the RTSP egress chain from
    # the analytics path so backpressure from the encoder can't stall the probe.
    q_enc = _elem(pipeline, "queue", f"q-enc-{index}")
    q_enc.set_property("max-size-buffers", 5)
    q_enc.set_property("leaky", 2)
    _link(osd, q_enc)

    conv_enc = _elem(pipeline, "nvvideoconvert", f"conv-enc-{index}")
    encoder = _elem(pipeline, "nvv4l2h264enc", f"h264-enc-{index}")
    encoder.set_property("bitrate", cfg.enc_bitrate)
    rtppay = _elem(pipeline, "rtph264pay", f"rtp-pay-{index}")
    rtppay.set_property("config-interval", 1)
    rtppay.set_property("pt", 96)

    # Use udpsink (fire-and-forget, never blocks) instead of rtspclientsink.
    # GstRtspServer reads from the UDP port and serves RTSP to MediaMTX.
    # This avoids the 60s RTSP client session timeout during TRT warmup.
    rtp_port = 5000 + index
    udpsink = _elem(pipeline, "udpsink", f"udp-sink-{index}")
    udpsink.set_property("host", "127.0.0.1")
    udpsink.set_property("port", rtp_port)
    udpsink.set_property("sync", False)
    _link(q_enc, conv_enc, encoder, rtppay, udpsink)


def build_pipeline(args, cfg: AppConfig, probe_fn) -> tuple:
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
    mux.set_property("batched-push-timeout", 4_000_000)
    mux.set_property("live-source", int(live))
    mux.set_property("nvbuf-memory-type", 0)

    for i, uri in enumerate(sources):
        _build_source_bin(p, cfg, i, uri, mux)

    # ── Inference + tracking (batched) ─────────────────────────────────────
    pgie = _elem(p, "nvinfer", "pgie")
    pgie.set_property("config-file-path", PGIE_CONFIG)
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

    # ── Attach analytics probe to the batched buffer ───────────────────────
    src_pad = q_analytics.get_static_pad("src")
    if src_pad is None:
        raise RuntimeError("Cannot acquire q-analytics src pad")
    src_pad.add_probe(Gst.PadProbeType.BUFFER, probe_fn, 0)
    log.info("Analytics probe attached → q-analytics:src (batched)")

    # ── Egress: drain (--no-rtsp) or demux → per-source OSD + RTSP ─────────
    rtsp_server = None
    if args.no_rtsp:
        sink_drain = _elem(p, "fakesink", "sink-drain")
        sink_drain.set_property("sync", False)
        sink_drain.set_property("async", False)
        q_drain = _elem(p, "queue", "q-drain")
        q_drain.set_property("max-size-buffers", 10)
        q_drain.set_property("leaky", 2)
        _link(q_analytics, q_drain, sink_drain)
    else:
        q_demux = _elem(p, "queue", "q-demux")
        demux = _elem(p, "nvstreamdemux", "demux")
        _link(q_analytics, q_demux, demux)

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
            launch = (
                f"( udpsrc address=127.0.0.1 port={rtp_port}"
                f' caps="application/x-rtp,media=video,encoding-name=H264,clock-rate=90000"'
                f" ! rtph264depay ! h264parse ! rtph264pay name=pay0 pt=96 )"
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
        "--source", required=True, action="append", metavar="URI",
        help="Video source URI. Repeat for multiple cameras. "
             "Examples: file:///data/videos/walking.mp4  rtsp://host:554/stream",
    )
    ap.add_argument(
        "--stream-name", action="append", metavar="NAME",
        help="RTSP egress path per source (default cam0, cam1, …). Repeat to match --source.",
    )
    ap.add_argument("--tracker", choices=["bytetrack", "nvdcf"], default="bytetrack")
    ap.add_argument("--no-rtsp", action="store_true",
                    help="Replace RTSP egress with fakesink (benchmarking)")
    ap.add_argument("--lines", default=LINES_CONFIG, metavar="PATH",
                    help="JSON file defining virtual lines for crossing detection")
    return ap


def main() -> None:
    args = _build_parser().parse_args()
    cfg = AppConfig.from_env()

    Gst.init(None)
    log.info("GStreamer initialised (%s)", Gst.version_string())

    lines = load_lines(args.lines)
    heatmap = HeatmapAccumulator(cfg.heatmap_rows, cfg.heatmap_cols)
    crossing = LineCrossingTracker(lines, max_state=cfg.max_track_state)
    registry = TrackRegistry(grace_frames=cfg.evict_grace_frames)
    stats = StatsCollector(interval_s=cfg.stats_interval_s)

    mqtt_pub = MQTTPublisher(cfg.mqtt_host, cfg.mqtt_port)
    mqtt_pub.connect()

    probe_fn = make_analytics_probe(cfg, mqtt_pub, heatmap, crossing, registry, stats)

    try:
        pipeline, rtsp_server = build_pipeline(args, cfg, probe_fn)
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
    try:
        loop.run()
    finally:
        pipeline.set_state(Gst.State.NULL)
        mqtt_pub.disconnect()
        log.info("Pipeline stopped cleanly.")


if __name__ == "__main__":
    main()
