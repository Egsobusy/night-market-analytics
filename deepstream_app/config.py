#!/usr/bin/env python3
"""
Night Market Analytics — edge pipeline configuration
====================================================
A single, env-driven config object replacing the module-level constants that
used to be scattered through ``main.py``.  Env-based (not YAML) on purpose:
docker-compose already injects ``MQTT_BROKER_HOST`` etc. as environment
variables, so this keeps one configuration mechanism and adds no new
dependency to the DeepStream container.

Every field has a sensible default, so the app runs with zero configuration
for local file testing and is fully overridable for deployment.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class AppConfig:
    # ── Messaging ──────────────────────────────────────────────────────────
    mqtt_host: str = "mosquitto"
    mqtt_port: int = 1883
    mediamtx_host: str = "mediamtx"
    topic_prefix: str = "night-market"

    # ── Muxer / network input geometry ─────────────────────────────────────
    # Heatmap + crossing normalisation are resolution-independent, but the
    # muxer output size is fixed here and shared with the backend consumer so
    # both sides agree on the coordinate space (kills the old magic 1920/1088).
    muxer_w: int = 1920
    muxer_h: int = 1088  # nearest stride-32 multiple ≥ 1080

    # ── Heatmap ────────────────────────────────────────────────────────────
    heatmap_rows: int = 36
    heatmap_cols: int = 64
    heatmap_interval: int = 30  # publish every N frames (~1 s @ 30 fps)

    # ── Tracking / eviction (Phase 1) ──────────────────────────────────────
    # Evict a track's crossing state only after it has been unseen this many
    # frames — must exceed the tracker's shadow-tracking age so brief
    # occlusions do not wipe mid-crossing sign history.
    evict_grace_frames: int = 45
    max_track_state: int = 5000
    sweep_interval: int = 15  # run the eviction sweep every N frames
    # Per-(track, line) debounce: a repeat crossing of the same track on the same
    # line within this many seconds of the last counted one is suppressed, so a
    # person stepping back and forth across the line counts once, not many times.
    crossing_cooldown_s: float = 2.0

    # ── Encoder / RTSP egress ──────────────────────────────────────────────
    enc_bitrate: int = 6_000_000

    # ── Live RTSP ingest (nvurisrcbin) ─────────────────────────────────────
    # latency = jitterbuffer ms; reconnect_interval = seconds of silence before
    # nvurisrcbin forces a reconnect (handles silent TCP stalls); rtp_protocol
    # "tcp" is robust on lossy networks, "udp" is lower latency.
    rtsp_latency_ms: int = 200
    rtsp_reconnect_interval_s: int = 8
    rtp_protocol: str = "tcp"   # "tcp" | "udp"

    # ── Observability ──────────────────────────────────────────────────────
    stats_interval_s: float = 10.0

    # ── Backend integration ────────────────────────────────────────────────
    backend_url: str = "http://backend:8000"
    lines_poll_interval_s: int = 5

    # ── Crossing snapshot capture (proof images) ───────────────────────────
    capture_enabled: bool = True
    capture_dir: str = "/captures"
    capture_max_per_cam: int = 200        # ring-buffer size per camera
    capture_min_interval_s: float = 0.25  # throttle per camera (≤4/s)
    capture_jpeg_quality: int = 85
    # Save a clean person crop per crossing (under <stream>/faces) for the
    # backend demographics worker. Follows the same per-camera capture toggle.
    capture_faces: bool = True
    # Demographics yield: on a frame already mapped to BGR (because a crossing
    # produced a proof image), harvest face crops for the K largest *un-sampled*
    # people in view — not just the one that crossed — and publish them on
    # ``<prefix>/face``. People near a crosser get analysed even if they never
    # crossed, lifting the sample count at ~no extra cost (the frame is already
    # mapped). ``face_min_width_px`` skips hopeless tiny far crops.
    face_harvest_per_frame: int = 3
    face_min_width_px: int = 40

    # ── Static-track suppression (fixed-object false positives) ────────────
    static_suppress: bool = True
    static_radius: float = 0.025    # normalised frame units a track may drift
    static_seconds: float = 20.0    # dwell-in-place before it's deemed static

    @classmethod
    def from_env(cls) -> "AppConfig":
        return cls(
            mqtt_host=os.environ.get("MQTT_BROKER_HOST", cls.mqtt_host),
            mqtt_port=_env_int("MQTT_BROKER_PORT", cls.mqtt_port),
            mediamtx_host=os.environ.get("MEDIAMTX_RTSP_HOST", cls.mediamtx_host),
            topic_prefix=os.environ.get("NM_TOPIC_PREFIX", cls.topic_prefix),
            muxer_w=_env_int("NM_MUXER_W", cls.muxer_w),
            muxer_h=_env_int("NM_MUXER_H", cls.muxer_h),
            heatmap_rows=_env_int("NM_HEATMAP_ROWS", cls.heatmap_rows),
            heatmap_cols=_env_int("NM_HEATMAP_COLS", cls.heatmap_cols),
            heatmap_interval=_env_int("NM_HEATMAP_INTERVAL", cls.heatmap_interval),
            evict_grace_frames=_env_int("NM_EVICT_GRACE_FRAMES", cls.evict_grace_frames),
            max_track_state=_env_int("NM_MAX_TRACK_STATE", cls.max_track_state),
            sweep_interval=_env_int("NM_SWEEP_INTERVAL", cls.sweep_interval),
            crossing_cooldown_s=_env_float("NM_CROSSING_COOLDOWN", cls.crossing_cooldown_s),
            enc_bitrate=_env_int("NM_ENC_BITRATE", cls.enc_bitrate),
            rtsp_latency_ms=_env_int("NM_RTSP_LATENCY_MS", cls.rtsp_latency_ms),
            rtsp_reconnect_interval_s=_env_int("NM_RTSP_RECONNECT_INTERVAL_S", cls.rtsp_reconnect_interval_s),
            rtp_protocol=os.environ.get("NM_RTP_PROTOCOL", cls.rtp_protocol),
            stats_interval_s=_env_float("NM_STATS_INTERVAL_S", cls.stats_interval_s),
            backend_url=os.environ.get("BACKEND_URL", cls.backend_url),
            lines_poll_interval_s=_env_int("NM_LINES_POLL_INTERVAL_S", cls.lines_poll_interval_s),
            capture_enabled=os.environ.get("NM_CAPTURE", "1") not in ("0", "false", "False"),
            capture_dir=os.environ.get("NM_CAPTURE_DIR", cls.capture_dir),
            capture_max_per_cam=_env_int("NM_CAPTURE_MAX_PER_CAM", cls.capture_max_per_cam),
            capture_min_interval_s=_env_float("NM_CAPTURE_MIN_INTERVAL_S", cls.capture_min_interval_s),
            capture_jpeg_quality=_env_int("NM_CAPTURE_JPEG_QUALITY", cls.capture_jpeg_quality),
            capture_faces=os.environ.get("NM_CAPTURE_FACES", "1") not in ("0", "false", "False"),
            face_harvest_per_frame=_env_int("NM_FACE_HARVEST_PER_FRAME", cls.face_harvest_per_frame),
            face_min_width_px=_env_int("NM_FACE_MIN_WIDTH", cls.face_min_width_px),
            static_suppress=os.environ.get("NM_STATIC_SUPPRESS", "1") not in ("0", "false", "False"),
            static_radius=_env_float("NM_STATIC_RADIUS", cls.static_radius),
            static_seconds=_env_float("NM_STATIC_SECONDS", cls.static_seconds),
        )
