#!/usr/bin/env python3
"""pyds-free analytics core (VirtualLine, LineCrossingTracker, TrackRegistry,
HeatmapAccumulator, StatsCollector, decide_object, load_lines) — unit-testable,
no GPU needed."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

log = logging.getLogger("analytics")

# A track is identified globally by (source_id, track_id).
TrackKey = Tuple[int, int]


# =============================================================================
# Virtual line + crossing detection
# =============================================================================

class VirtualLine:
    """Directed line segment in normalised [0,1]×[0,1] coords. Sign flip of the
    cross product (P1→P2)×(P1→point) = crossing; IN = onto the right side of
    P1→P2 (normal (-dy,dx), matches the UI arrow)."""

    __slots__ = ("line_id", "p1", "p2", "_len", "_slack_t")

    # Endpoint tolerance as a fraction of segment length, so near-endpoint
    # crossings aren't lost to float jitter.
    ENDPOINT_SLACK = 0.12

    # Absolute floor for that tolerance (normalised frame units) — a short
    # line has almost no slack in proportional terms otherwise.
    ENDPOINT_SLACK_ABS = 0.02

    def __init__(self, line_id: str, x1: float, y1: float, x2: float, y2: float) -> None:
        self.line_id = line_id
        self.p1 = (x1, y1)
        self.p2 = (x2, y2)
        self._len = max(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5, 1e-9)
        self._slack_t = max(self.ENDPOINT_SLACK, self.ENDPOINT_SLACK_ABS / self._len)

    @property
    def endpoint_slack_t(self) -> float:
        """Effective endpoint tolerance in segment-parameter (t) units."""
        return self._slack_t

    def side(self, x: float, y: float) -> float:
        """Signed scalar (z-component of the cross product)."""
        return (
            (self.p2[0] - self.p1[0]) * (y - self.p1[1])
            - (self.p2[1] - self.p1[1]) * (x - self.p1[0])
        )

    def signed_distance(self, x: float, y: float) -> float:
        """Signed perpendicular distance, normalised to frame units [0,1]."""
        return self.side(x, y) / self._len

    def projection_t(self, x: float, y: float) -> float:
        """Where the point projects along P1→P2 (0 = P1, 1 = P2)."""
        dx, dy = self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]
        return ((x - self.p1[0]) * dx + (y - self.p1[1]) * dy) / (self._len * self._len)

    def crossing_param(self, ax: float, ay: float, bx: float, by: float) -> Optional[float]:
        """Intersection param t of movement A→B with this line, or None if no intersection."""
        rx, ry = self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]
        sx, sy = bx - ax, by - ay
        denom = rx * sy - ry * sx
        if denom == 0.0:
            return None
        qpx, qpy = ax - self.p1[0], ay - self.p1[1]
        t = (qpx * sy - qpy * sx) / denom          # position along P1→P2
        u = (qpx * ry - qpy * rx) / denom          # position along A→B
        if -self._slack_t <= t <= 1.0 + self._slack_t and 0.0 <= u <= 1.0:
            return t
        return None


class LineCrossingTracker:
    """Detects line crossings from per-track centroid updates; state is capped
    (``prune``) as a leak guard since track IDs grow unbounded over 24/7 uptime."""

    # Hysteresis band (fraction of frame) past the line before a crossing confirms.
    DEFAULT_BAND = 0.010

    # Debounce: repeat crossing of same track/line within this window is suppressed.
    # 0 = disabled (deterministic tests); edge sets via NM_CROSSING_COOLDOWN.
    DEFAULT_COOLDOWN_S = 0.0

    def __init__(
        self,
        lines: Optional[List[VirtualLine]] = None,
        max_state: int = 5000,
        lines_by_source: Optional[Dict[int, List[VirtualLine]]] = None,
        band: float = DEFAULT_BAND,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
    ) -> None:
        # lines_by_source takes priority; lines is the global fallback for all sources
        self._global_lines: List[VirtualLine] = list(lines or [])
        self._lines_by_source: Dict[int, List[VirtualLine]] = dict(lines_by_source or {})
        self.max_state = max_state
        self.band = band
        self.cooldown_s = cooldown_s
        # key -> (committed_side: -1|0|+1, last_frame: int)
        self._state: Dict[Tuple[int, int, str], Tuple[int, int]] = {}
        # key -> timestamp of the last *counted* crossing (debounce anchor).
        self._last_cross: Dict[Tuple[int, int, str], float] = {}
        # (source_id, line_id) -> {class -> {"in": n, "out": n}} — cumulative
        self._counts: Dict[Tuple[int, str], Dict[str, Dict[str, int]]] = {}

    def set_lines(self, lines_by_source: Dict[int, List[VirtualLine]]) -> None:
        """Hot-swap line sets per source. Atomic dict replace — safe under the GIL."""
        self._lines_by_source = lines_by_source
        # Drop counters for lines that no longer exist on their source
        valid = {
            (src, line.line_id)
            for src, lines in lines_by_source.items()
            for line in lines
        }
        self._counts = {k: v for k, v in self._counts.items() if k in valid}

    def counts_for(self, source_id: int) -> Dict[str, Dict[str, Dict[str, int]]]:
        """{line_id: {class: {"in": n, "out": n}}} for one source."""
        return {
            line.line_id: self._counts.get((source_id, line.line_id), {})
            for line in self._lines_for(source_id)
        }

    def _lines_for(self, source_id: int) -> List[VirtualLine]:
        if self._lines_by_source:
            return self._lines_by_source.get(source_id, [])
        return self._global_lines

    def lines_for(self, source_id: int) -> List[VirtualLine]:
        """Public accessor — the OSD overlay needs the active lines per source."""
        return self._lines_for(source_id)

    def update(
        self,
        source_id: int,
        track_id: int,
        norm_x: float,
        norm_y: float,
        frame_idx: int,
        obj_class: str = "person",
        timestamp: Optional[float] = None,
    ) -> List[Dict]:
        """Feed one centroid observation; return crossing events as
        {line_id, direction, class, track_id, source_id, timestamp} dicts."""
        ts = time.time() if timestamp is None else timestamp
        events: List[Dict] = []

        for line in self._lines_for(source_id):
            d = line.signed_distance(norm_x, norm_y)
            key = (source_id, track_id, line.line_id)
            committed = self._state.get(key, (0, 0))[0]

            # Which side is the track *clearly* on now? None = inside the band.
            if d > self.band:
                clear_side = 1
            elif d < -self.band:
                clear_side = -1
            else:
                clear_side = 0

            if clear_side != 0:
                if committed == 0:
                    committed = clear_side          # first clear reading — arm, no count
                elif clear_side != committed:
                    # count only if within the drawn segment span
                    t = line.projection_t(norm_x, norm_y)
                    within = -line.endpoint_slack_t <= t <= 1.0 + line.endpoint_slack_t
                    committed = clear_side          # commit regardless (it did move)
                    last = self._last_cross.get(key)  # debounce repeat crossings
                    debounced = (
                        self.cooldown_s > 0.0
                        and last is not None
                        and (ts - last) < self.cooldown_s
                    )
                    if within and not debounced:
                        self._last_cross[key] = ts
                        direction = "in" if clear_side > 0 else "out"
                        self._bump(source_id, line.line_id, obj_class, direction)
                        events.append({
                            "line_id": line.line_id,
                            "direction": direction,
                            "class": obj_class,
                            "track_id": int(track_id),
                            "source_id": int(source_id),
                            "timestamp": ts,
                        })

            self._state[key] = (committed, frame_idx)

        return events

    def _bump(self, source_id: int, line_id: str, obj_class: str, direction: str) -> None:
        line_counts = self._counts.setdefault((source_id, line_id), {})
        cls_counts = line_counts.setdefault(obj_class, {"in": 0, "out": 0})
        cls_counts[direction] += 1

    def evict(self, source_id: int, track_id: int) -> None:
        """Drop all line state for a track that has left the scene."""
        for line in self._lines_for(source_id):
            self._state.pop((source_id, track_id, line.line_id), None)
            self._last_cross.pop((source_id, track_id, line.line_id), None)
        # Also clear any stale keys from previously removed lines
        stale = [k for k in self._state if k[0] == source_id and k[1] == track_id]
        for k in stale:
            del self._state[k]
        stale_x = [k for k in self._last_cross if k[0] == source_id and k[1] == track_id]
        for k in stale_x:
            del self._last_cross[k]

    def prune(self) -> int:
        """Drop oldest entries past ``max_state``; returns count removed (normally 0)."""
        excess = len(self._state) - self.max_state
        if excess <= 0:
            return 0
        oldest = sorted(self._state, key=lambda k: self._state[k][-1])[:excess]
        for k in oldest:
            del self._state[k]
            self._last_cross.pop(k, None)
        log.warning("LineCrossingTracker pruned %d stale entries (cap=%d)", excess, self.max_state)
        return excess

    def __len__(self) -> int:
        return len(self._state)


# =============================================================================
# Track registry — occlusion-tolerant eviction (Phase 1.2)
# =============================================================================

class TrackRegistry:
    """Evicts a track's crossing state only after ``grace_frames`` unseen frames,
    so brief tracker occlusion doesn't wipe mid-crossing side-sign history."""

    def __init__(self, grace_frames: int = 45) -> None:
        self.grace_frames = grace_frames
        self._last_seen: Dict[TrackKey, int] = {}

    def mark_seen(self, source_id: int, track_id: int, frame_idx: int) -> None:
        self._last_seen[(source_id, track_id)] = frame_idx

    def sweep(self, current_frame: int) -> List[TrackKey]:
        """Return (and forget) keys unseen past the grace window; caller evicts their state."""
        evicted = [
            key for key, last in self._last_seen.items()
            if current_frame - last > self.grace_frames
        ]
        for key in evicted:
            del self._last_seen[key]
        return evicted

    def __len__(self) -> int:
        return len(self._last_seen)


# =============================================================================
# Static-track suppression — kill persistent false positives on fixed objects
# =============================================================================

class StaticTrackSuppressor:
    """Flags tracks stuck within ``radius`` of one spot for ``min_seconds`` (catches
    fixed-object false positives that a confidence threshold can't remove);
    self-heals once the track moves. Also suppresses genuinely motionless people."""

    def __init__(self, radius: float = 0.025, min_seconds: float = 20.0) -> None:
        self.radius = radius
        self.min_seconds = min_seconds
        # key -> (anchor_x, anchor_y, settled_since_ts, last_ts)
        self._state: Dict[TrackKey, Tuple[float, float, float, float]] = {}

    def update(
        self,
        source_id: int,
        track_id: int,
        norm_x: float,
        norm_y: float,
        timestamp: Optional[float] = None,
    ) -> bool:
        """Feed one centroid; return True if this track is currently static."""
        ts = time.time() if timestamp is None else timestamp
        key = (source_id, track_id)
        anchor = self._state.get(key)
        if anchor is None:
            self._state[key] = (norm_x, norm_y, ts, ts)
            return False
        ax, ay, since, _ = anchor
        moved = ((norm_x - ax) ** 2 + (norm_y - ay) ** 2) ** 0.5
        if moved > self.radius:
            # Re-anchor where it moved to and restart the dwell timer.
            self._state[key] = (norm_x, norm_y, ts, ts)
            return False
        self._state[key] = (ax, ay, since, ts)
        return (ts - since) >= self.min_seconds

    def evict(self, source_id: int, track_id: int) -> None:
        self._state.pop((source_id, track_id), None)

    def prune(self, max_state: int = 5000) -> int:
        """Drop the oldest entries if the dict exceeds ``max_state`` (leak guard)."""
        excess = len(self._state) - max_state
        if excess <= 0:
            return 0
        oldest = sorted(self._state, key=lambda k: self._state[k][-1])[:excess]
        for k in oldest:
            del self._state[k]
        return excess

    def __len__(self) -> int:
        return len(self._state)


# =============================================================================
# Heatmap accumulator — windowed density (Phase 1.1)
# =============================================================================

class HeatmapAccumulator:
    """Resolution-independent density grid; ``reset`` is called after each publish
    so each grid covers one interval only, not an all-time cumulative total."""

    def __init__(self, rows: int = 36, cols: int = 64) -> None:
        self.rows = rows
        self.cols = cols
        self._grid = np.zeros((rows, cols), dtype=np.int32)

    def update(self, norm_x: float, norm_y: float) -> None:
        col = min(int(norm_x * self.cols), self.cols - 1)
        row = min(int(norm_y * self.rows), self.rows - 1)
        self._grid[row, col] += 1

    def snapshot(self) -> List[List[int]]:
        return self._grid.tolist()

    def total(self) -> int:
        return int(self._grid.sum())

    def reset(self) -> None:
        self._grid[:] = 0


# =============================================================================
# Stats collector — periodic throughput numbers for the evaluation chapter
# =============================================================================

class StatsCollector:
    """Accumulates counters and returns a stats snapshot (FPS, objects/frame,
    crossings) once per ``interval_s``, for logging."""

    def __init__(self, interval_s: float = 10.0) -> None:
        self.interval_s = interval_s
        self._t0 = time.monotonic()
        self._frames = 0
        self._objects = 0
        self._crossings = 0

    def record(self, frames: int, objects: int, crossings: int) -> None:
        self._frames += frames
        self._objects += objects
        self._crossings += crossings

    def maybe_emit(self, now: Optional[float] = None) -> Optional[Dict]:
        """Return a stats dict once per interval, else None. Resets counters."""
        t = time.monotonic() if now is None else now
        elapsed = t - self._t0
        if elapsed < self.interval_s:
            return None
        fps = self._frames / elapsed if elapsed > 0 else 0.0
        stats = {
            "window_s": round(elapsed, 2),
            "fps": round(fps, 2),
            "frames": self._frames,
            "objects": self._objects,
            "avg_objects_per_frame": round(self._objects / self._frames, 2) if self._frames else 0.0,
            "crossings": self._crossings,
        }
        self._t0 = t
        self._frames = self._objects = self._crossings = 0
        return stats


# =============================================================================
# Per-object decision — what the probe should do with one detected object
# =============================================================================

@dataclass
class ObjectDecision:
    """Verdict for one object: drop, or keep + report crossing/face/analytics outcomes."""

    drop: bool
    crossing_events: List[Dict]
    face_harvest_candidate: Optional[Tuple[float, int, Tuple[float, float, float, float]]]
    analytics_entry: Optional[Dict]


def decide_object(
    *,
    obj_class: str,
    confidence: float,
    track_id: int,
    source_id: int,
    stream_name: str,
    rect_left: float,
    rect_top: float,
    rect_width: float,
    rect_height: float,
    frame_w: int,
    frame_h: int,
    batch_idx: int,
    thresholds: Dict[str, float],
    crossing: LineCrossingTracker,
    heatmap: HeatmapAccumulator,
    registry: TrackRegistry,
    suppressor: Optional[StaticTrackSuppressor] = None,
    capture_faces: bool = False,
    face_min_width_px: float = 0,
    already_face_sampled: bool = False,
    publish_bbox: bool = False,
) -> ObjectDecision:
    """Confidence gate + static suppression, then feed survivors to crossing/heatmap/registry."""
    thr = thresholds.get(obj_class, 0.0)
    if thr > 0.0 and 0.0 <= confidence < thr:
        return ObjectDecision(drop=True, crossing_events=[], face_harvest_candidate=None, analytics_entry=None)

    norm_x = min(1.0, max(0.0, (rect_left + rect_width * 0.5) / frame_w))
    norm_y = min(1.0, max(0.0, (rect_top + rect_height * 0.5) / frame_h))

    if suppressor is not None and suppressor.update(source_id, track_id, norm_x, norm_y):
        return ObjectDecision(drop=True, crossing_events=[], face_harvest_candidate=None, analytics_entry=None)

    heatmap.update(norm_x, norm_y)
    events = crossing.update(source_id, track_id, norm_x, norm_y, batch_idx, obj_class)
    registry.mark_seen(source_id, track_id, batch_idx)

    face_candidate = None
    if (capture_faces and obj_class == "person"
            and rect_width >= face_min_width_px and not already_face_sampled):
        face_candidate = (
            rect_width * rect_height, track_id,
            (rect_left, rect_top, rect_width, rect_height),
        )

    analytics_entry = None
    if publish_bbox:
        analytics_entry = {
            "sensor_id": stream_name,
            "object_id": int(track_id),
            "bbox": {
                "topleftx": float(rect_left),
                "toplefty": float(rect_top),
                "bottomrightx": float(rect_left + rect_width),
                "bottomrighty": float(rect_top + rect_height),
            },
        }

    return ObjectDecision(
        drop=False, crossing_events=events,
        face_harvest_candidate=face_candidate, analytics_entry=analytics_entry,
    )


# =============================================================================
# Config loading
# =============================================================================

def load_lines(path: str) -> List[VirtualLine]:
    """Parse config_lines.json → list[VirtualLine]. Falls back to a centre line."""
    try:
        raw = json.loads(Path(path).read_text())
        lines = [
            VirtualLine(d["line_id"], d["x1"], d["y1"], d["x2"], d["y2"])
            for d in raw.get("lines", [])
        ]
        log.info("Loaded %d virtual line(s) from %s", len(lines), path)
        if not lines:
            log.warning("No lines defined in %s", path)
        return lines
    except FileNotFoundError:
        log.warning("Lines config not found at %s — using horizontal centre line", path)
        return [VirtualLine("default", 0.0, 0.5, 1.0, 0.5)]
    except (KeyError, ValueError, TypeError) as exc:
        log.error("Failed to parse lines config %s: %s", path, exc)
        return [VirtualLine("default", 0.0, 0.5, 1.0, 0.5)]


# =============================================================================
# Backend sync — pure helpers shared by main()'s startup and hot-reload poller
# =============================================================================

DEFAULT_THRESHOLDS: Dict[str, float] = {"person": 0.45, "car": 0.40, "motorcycle": 0.40}


def build_lines_by_source(cameras_data: list, stream_names: List[str]) -> Dict[int, List[VirtualLine]]:
    """Build {source_index → [VirtualLine]} from a /cameras/active payload."""
    result: Dict[int, List[VirtualLine]] = {}
    for i, name in enumerate(stream_names):
        cam = next((c for c in cameras_data if c["name"] == name), None)
        if cam:
            result[i] = [
                VirtualLine(l["line_id"], l["x1"], l["y1"], l["x2"], l["y2"])
                for l in cam.get("lines", [])
            ]
    return result


def lines_hash(lines_by_source: Dict[int, List[VirtualLine]]) -> str:
    """Comparable fingerprint of a lines map, for cheap hot-reload change detection."""
    return str({k: [(l.line_id, l.p1, l.p2) for l in v] for k, v in lines_by_source.items()})


def capture_streams_from(cameras_data: list) -> set:
    """Camera names with proof capture enabled (default on)."""
    return {c["name"] for c in cameras_data if c.get("capture", True)}


def thresholds_from_settings(settings: dict) -> Dict[str, float]:
    """Map a /api/settings payload → {class_name: min_confidence}."""
    return {
        cls: float(settings.get(f"thr_{cls}", default))
        for cls, default in DEFAULT_THRESHOLDS.items()
    }
