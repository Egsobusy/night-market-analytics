#!/usr/bin/env python3
"""
Night Market Analytics — pure-Python analytics core
===================================================
This module holds every piece of analytics logic that does **not** depend on
GStreamer / DeepStream (`pyds`).  Keeping it import-free of `pyds` means the
whole module can be unit-tested on a laptop with no GPU (see ``tests/``).

Contents
--------
  • VirtualLine          — directed line segment + side test (cross product)
  • LineCrossingTracker  — emits IN/OUT events on sign flips, bounded memory
  • TrackRegistry        — last-seen bookkeeping + occlusion-tolerant eviction
  • HeatmapAccumulator   — per-window density grid (reset after each publish)
  • StatsCollector       — periodic FPS / throughput stats for the eval chapter
  • load_lines           — parse config_lines.json

Design notes (thesis)
---------------------
The probe in ``main.py`` is a thin adapter: it reads ``NvDsBatchMeta`` from the
GPU buffer and calls into the classes here.  All correctness-sensitive logic
(crossing direction, eviction grace, heatmap windowing) lives here so it can be
reasoned about and tested deterministically.
"""

from __future__ import annotations

import json
import logging
import time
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
    """
    A directed line segment in normalised frame coordinates [0,1]×[0,1].

    The sign of the 2-D cross product of (P1→P2) with (P1→point) tells us which
    side of the line the point is on.  A change of sign between two consecutive
    observations of the same track means the track crossed the (infinite) line;
    ``crossing_param`` additionally checks that the crossing happened within the
    drawn segment, so walking past an endpoint never counts.

    Direction convention (screen coordinates, y grows downward):
      sign goes − → +  ⇒  "in"   (track moves onto the RIGHT side of P1→P2)
      sign goes + → −  ⇒  "out"  (track moves onto the LEFT  side of P1→P2)

    "Right side of P1→P2" = the side the normal (-dy, dx) points to.  The UI
    draws this normal as the IN arrow so the convention is visible to the user.
    """

    __slots__ = ("line_id", "p1", "p2", "_len")

    # Tolerance beyond the segment endpoints (fraction of segment length) so a
    # person crossing exactly at an endpoint is not lost to float jitter.
    ENDPOINT_SLACK = 0.05

    def __init__(self, line_id: str, x1: float, y1: float, x2: float, y2: float) -> None:
        self.line_id = line_id
        self.p1 = (x1, y1)
        self.p2 = (x2, y2)
        self._len = max(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5, 1e-9)

    def side(self, x: float, y: float) -> float:
        """Signed scalar (z-component of the cross product)."""
        return (
            (self.p2[0] - self.p1[0]) * (y - self.p1[1])
            - (self.p2[1] - self.p1[1]) * (x - self.p1[0])
        )

    def signed_distance(self, x: float, y: float) -> float:
        """Perpendicular distance from the point to the line, signed by side.

        Normalised by the segment length so the value is the true distance in
        frame units [0,1] — this is what the crossing hysteresis band compares
        against, independent of how long the drawn line is.
        """
        return self.side(x, y) / self._len

    def projection_t(self, x: float, y: float) -> float:
        """Where the point projects along P1→P2 (0 = P1, 1 = P2).

        Used to check the crossing happened *within the drawn span*, not past
        an endpoint — works for hysteresis (uses the current point, not a
        movement segment).
        """
        dx, dy = self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]
        return ((x - self.p1[0]) * dx + (y - self.p1[1]) * dy) / (self._len * self._len)

    def crossing_param(self, ax: float, ay: float, bx: float, by: float) -> Optional[float]:
        """
        Intersection parameter t of the movement segment A→B with this line,
        where the intersection point is P1 + t·(P2−P1).  Returns None when the
        two segments do not actually intersect (parallel, or the track crossed
        the infinite line beyond the drawn endpoints).
        """
        rx, ry = self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]
        sx, sy = bx - ax, by - ay
        denom = rx * sy - ry * sx
        if denom == 0.0:
            return None
        qpx, qpy = ax - self.p1[0], ay - self.p1[1]
        t = (qpx * sy - qpy * sx) / denom          # position along P1→P2
        u = (qpx * ry - qpy * rx) / denom          # position along A→B
        if -self.ENDPOINT_SLACK <= t <= 1.0 + self.ENDPOINT_SLACK and 0.0 <= u <= 1.0:
            return t
        return None


class LineCrossingTracker:
    """
    Detects line crossings from a stream of per-track centroid updates.

    State
    -----
    One entry per (source_id, track_id, line_id) holding the last observed
    *side* sign and the frame index it was last updated.  ``evict`` removes a
    track's entries when the registry decides the track is gone; ``prune``
    enforces a hard upper bound on the number of entries as a leak guard for
    24/7 operation (Phase 1.3).

    Why bounded memory matters
    --------------------------
    Track IDs are monotonic — a busy night market produces thousands of unique
    IDs per hour.  Without a cap the state dict grows without limit.  The cap is
    a safety net; under normal operation ``TrackRegistry``-driven eviction keeps
    the dict far below it.
    """

    # Hysteresis band (fraction of the frame). A track must be at least this far
    # past the line — on the *new* side — before a crossing is confirmed. This
    # is the fix for over-counting: a centroid jittering by a few pixels right
    # on the line no longer produces a burst of alternating in/out events; the
    # track has to genuinely move across.  ~1.5% of the frame ≈ 16 px at 1080p.
    DEFAULT_BAND = 0.015

    # Per-(track, line) debounce. After a crossing is counted, any further
    # crossing of the *same track on the same line* within this many seconds is
    # suppressed (the side state still updates, it just isn't tallied). This is
    # the fix for one person loitering and stepping back and forth across the
    # drawn line: the band already kills sub-pixel jitter, but a real to-and-fro
    # walk produces several genuine crossings — debouncing collapses them to one.
    # A legitimate enter-then-leave happens minutes apart, far beyond this window,
    # so it is unaffected. 0 disables the debounce (the default here, so the core
    # stays policy-free and unit tests are deterministic); the edge enables it via
    # ``AppConfig.crossing_cooldown_s`` (NM_CROSSING_COOLDOWN, default 2 s).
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
        #   committed_side is the side the track is *known* to be on; it only
        #   changes once the track moves a full band past the line.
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
        """
        Feed one centroid observation; return any crossing events produced.

        Counting model (hysteresis)
        ---------------------------
        Each (track, line) remembers the *committed side* it is on. A crossing
        is emitted only when the track moves at least ``band`` past the line
        onto the other side **and** projects within the drawn segment span.
        Tiny jitter around the line stays inside the band and is ignored — so
        one real pass produces exactly one count, never a burst.

        Each event is a plain dict:
          { line_id, direction, class, track_id, source_id, timestamp }
        """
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
                    # Genuine crossing onto the other side. Count it only if the
                    # crossing point is within the drawn segment span.
                    t = line.projection_t(norm_x, norm_y)
                    within = -line.ENDPOINT_SLACK <= t <= 1.0 + line.ENDPOINT_SLACK
                    committed = clear_side          # commit regardless (it did move)
                    # Debounce: ignore a repeat crossing of the same track on the
                    # same line within cooldown_s of the last counted one (a person
                    # walking back and forth across the line is one visit, not many).
                    last = self._last_cross.get(key)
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
        """
        Hard-cap guard: if state exceeds ``max_state`` drop the oldest entries
        (by last-updated frame).  Returns the number of entries removed.
        Should be a no-op in normal operation.
        """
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
    """
    Tracks the last frame index each (source_id, track_id) was seen and decides
    when a track is *really* gone.

    Why this exists
    ---------------
    DeepStream's tracker legitimately drops an object from ``obj_meta_list`` for
    a few frames during a brief occlusion while still holding the track
    internally.  The old pipeline evicted crossing state on the *first* missed
    frame, which wiped the side-sign history mid-crossing → missed or
    double-counted crossings.  Here a track is only evicted after it has been
    unseen for ``grace_frames`` consecutive frames, comfortably longer than the
    tracker's own shadow-tracking age.
    """

    def __init__(self, grace_frames: int = 45) -> None:
        self.grace_frames = grace_frames
        self._last_seen: Dict[TrackKey, int] = {}

    def mark_seen(self, source_id: int, track_id: int, frame_idx: int) -> None:
        self._last_seen[(source_id, track_id)] = frame_idx

    def sweep(self, current_frame: int) -> List[TrackKey]:
        """
        Return (and forget) the keys whose last-seen frame is older than the
        grace window.  The caller is responsible for evicting the corresponding
        crossing state.
        """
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
    """
    Flags tracks that sit still on a fixed spot for too long.

    Why this exists
    ---------------
    The detector sometimes locks onto a *fixed object* (a menu board, a standee,
    a bin) and the tracker keeps that phantom ID alive indefinitely — including
    on frames where the detector doesn't fire, where it survives as a
    shadow-tracked object with negative confidence. Raising the confidence
    threshold can't remove it (a shadow track bypasses the gate, and a genuinely
    over-confident false positive sits above any sane threshold). A real shopper
    moves; a fixed object never does — so we suppress any track that stays within
    ``radius`` (normalised frame units) of where we first saw it settle for at
    least ``min_seconds``.

    Self-healing: the moment a track moves beyond ``radius`` the anchor resets
    and the dwell timer restarts, so it stops being suppressed immediately. This
    only removes the object from the current frame's metadata (OSD / heatmap /
    counting / face capture) — the tracker keeps its own internal state, and a
    static object never crosses a line anyway, so counts are unaffected.

    Trade-off: a person standing genuinely still longer than ``min_seconds``
    (e.g. eating at a standing table) is also suppressed until they move. Tune
    ``min_seconds`` up or disable via ``NM_STATIC_SUPPRESS=0`` if that matters.
    """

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
    """
    2-D density grid of tracked-object centroids, normalised to the frame so the
    matrix is resolution-independent.

    Windowed semantics (the fix)
    ----------------------------
    The probe calls ``update`` for every object every frame and ``snapshot`` +
    ``reset`` once per publish interval.  Each published grid therefore counts
    object-presence over the **last interval only** (a rate), not an all-time
    cumulative total.  This matches the front-end ``SafetyDashboard`` which does
    ``grid = max(grid, incoming)`` then decays — a cumulative input would latch
    every visited cell to red forever.
    """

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
    """
    Accumulates lightweight counters and, once per ``interval_s``, returns a
    stats snapshot (FPS, objects/frame, crossings) for logging.  Deliberately
    log-based rather than a Prometheus server — for a 2–3 camera thesis a
    periodic structured log line is enough to populate the evaluation tables
    without standing up a metrics stack.
    """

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
