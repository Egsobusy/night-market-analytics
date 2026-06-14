"""
Unit tests for the pyds-free analytics core.

Run (no GPU needed):
    cd deepstream_app && python -m pytest tests/ -v
"""

import json

import pytest

from analytics import (
    HeatmapAccumulator,
    LineCrossingTracker,
    StatsCollector,
    TrackRegistry,
    VirtualLine,
    load_lines,
)

# A horizontal centre line: side(x, y) reduces to (y - 0.5).
CENTRE = VirtualLine("centre", 0.0, 0.5, 1.0, 0.5)


# ── VirtualLine ──────────────────────────────────────────────────────────────

def test_side_sign_above_below():
    assert CENTRE.side(0.5, 0.3) < 0      # above the line
    assert CENTRE.side(0.5, 0.7) > 0      # below the line
    assert CENTRE.side(0.5, 0.5) == 0     # exactly on the line


def test_side_vertical_line():
    v = VirtualLine("v", 0.5, 0.0, 0.5, 1.0)   # side reduces to -(x - 0.5)
    assert v.side(0.3, 0.5) > 0
    assert v.side(0.7, 0.5) < 0


# ── LineCrossingTracker ──────────────────────────────────────────────────────

def test_clean_crossing_emits_one_in_event():
    t = LineCrossingTracker([CENTRE])
    assert t.update(0, 1, 0.5, 0.3, frame_idx=1) == []        # first obs, no event
    evts = t.update(0, 1, 0.5, 0.7, frame_idx=2)               # crossed downward
    assert len(evts) == 1
    assert evts[0]["direction"] == "in"
    assert evts[0]["track_id"] == 1


def test_reverse_crossing_emits_out():
    t = LineCrossingTracker([CENTRE])
    t.update(0, 1, 0.5, 0.7, frame_idx=1)
    evts = t.update(0, 1, 0.5, 0.3, frame_idx=2)
    assert [e["direction"] for e in evts] == ["out"]


def test_no_event_when_staying_on_one_side():
    t = LineCrossingTracker([CENTRE])
    t.update(0, 1, 0.5, 0.2, frame_idx=1)
    assert t.update(0, 1, 0.5, 0.3, frame_idx=2) == []
    assert t.update(0, 1, 0.5, 0.1, frame_idx=3) == []


def test_on_line_does_not_emit():
    t = LineCrossingTracker([CENTRE])
    t.update(0, 1, 0.5, 0.3, frame_idx=1)
    assert t.update(0, 1, 0.5, 0.5, frame_idx=2) == []        # lands exactly on line


def test_separate_tracks_and_sources_independent():
    t = LineCrossingTracker([CENTRE])
    t.update(0, 1, 0.5, 0.3, frame_idx=1)
    t.update(1, 1, 0.5, 0.3, frame_idx=1)                      # same track id, diff source
    assert t.update(0, 1, 0.5, 0.7, frame_idx=2)               # source 0 crosses
    assert t.update(1, 1, 0.5, 0.7, frame_idx=2)               # source 1 crosses independently


def test_evict_removes_state():
    t = LineCrossingTracker([CENTRE])
    t.update(0, 1, 0.5, 0.3, frame_idx=1)
    assert len(t) == 1
    t.evict(0, 1)
    assert len(t) == 0
    # After eviction the next observation is treated as a fresh track (no event).
    assert t.update(0, 1, 0.5, 0.7, frame_idx=2) == []


def test_prune_enforces_hard_cap():
    t = LineCrossingTracker([CENTRE], max_state=10)
    for tid in range(25):
        t.update(0, tid, 0.5, 0.3, frame_idx=tid)
    removed = t.prune()
    assert removed == 15
    assert len(t) == 10


def test_no_event_beyond_segment_endpoints():
    """Sign flips across the infinite line but outside the drawn segment must not count."""
    short = VirtualLine("short", 0.4, 0.5, 0.6, 0.5)   # centre 20%-wide segment
    t = LineCrossingTracker([short])
    # Track walks downward far to the left of the segment (x=0.1)
    t.update(0, 1, 0.1, 0.3, frame_idx=1)
    assert t.update(0, 1, 0.1, 0.7, frame_idx=2) == []
    # And far to the right (x=0.9)
    t.update(0, 2, 0.9, 0.3, frame_idx=1)
    assert t.update(0, 2, 0.9, 0.7, frame_idx=2) == []
    # But through the middle it counts
    t.update(0, 3, 0.5, 0.3, frame_idx=1)
    assert len(t.update(0, 3, 0.5, 0.7, frame_idx=2)) == 1


def test_crossing_param_inside_and_outside():
    assert CENTRE.crossing_param(0.5, 0.3, 0.5, 0.7) == pytest.approx(0.5)
    assert CENTRE.crossing_param(2.0, 0.3, 2.0, 0.7) is None    # beyond P2
    assert CENTRE.crossing_param(0.2, 0.3, 0.3, 0.4) is None    # does not reach the line


def test_in_direction_is_right_of_arrow():
    """For P1→P2 pointing right (+x), IN = crossing downward (right side, y-down coords)."""
    t = LineCrossingTracker([CENTRE])
    t.update(0, 1, 0.5, 0.3, frame_idx=1)
    assert t.update(0, 1, 0.5, 0.7, frame_idx=2)[0]["direction"] == "in"
    # Reversed line: P2→P1 flips the convention
    rev = VirtualLine("rev", 1.0, 0.5, 0.0, 0.5)
    t2 = LineCrossingTracker([rev])
    t2.update(0, 1, 0.5, 0.3, frame_idx=1)
    assert t2.update(0, 1, 0.5, 0.7, frame_idx=2)[0]["direction"] == "out"


def test_counts_accumulate_per_line():
    t = LineCrossingTracker([CENTRE])
    t.update(0, 1, 0.5, 0.3, frame_idx=1)
    t.update(0, 1, 0.5, 0.7, frame_idx=2)   # in
    t.update(0, 1, 0.5, 0.3, frame_idx=3)   # out
    t.update(0, 2, 0.5, 0.7, frame_idx=3)
    t.update(0, 2, 0.5, 0.3, frame_idx=4)   # out
    counts = t.counts_for(0)
    assert counts["centre"]["person"] == {"in": 1, "out": 2}
    # other sources are independent and start with no counts
    assert t.counts_for(1) == {"centre": {}}


def test_jitter_on_line_does_not_overcount():
    """The core fix: a centroid wobbling right on the line must NOT rack up counts."""
    t = LineCrossingTracker([CENTRE], band=0.02)
    t.update(0, 1, 0.5, 0.3, frame_idx=1)           # arrive above → committed
    # Wobble across the geometric line but all within the hysteresis band
    evts = []
    for i, y in enumerate([0.49, 0.51, 0.49, 0.51, 0.50, 0.49, 0.51], start=2):
        evts += t.update(0, 1, 0.5, y, frame_idx=i)
    assert evts == []                                # jitter ignored
    # A genuine full crossing still counts exactly once
    evts2 = t.update(0, 1, 0.5, 0.8, frame_idx=20)
    assert len(evts2) == 1 and evts2[0]["direction"] == "in"


def test_per_class_counts_independently():
    t = LineCrossingTracker([CENTRE])
    t.update(0, 1, 0.5, 0.3, 1, obj_class="car")
    t.update(0, 1, 0.5, 0.7, 2, obj_class="car")        # car in
    t.update(0, 2, 0.5, 0.3, 1, obj_class="person")
    t.update(0, 2, 0.5, 0.7, 2, obj_class="person")     # person in
    c = t.counts_for(0)["centre"]
    assert c["car"] == {"in": 1, "out": 0}
    assert c["person"] == {"in": 1, "out": 0}
    # events carry the class
    t.update(0, 3, 0.5, 0.3, 1, obj_class="motorcycle")
    evt = t.update(0, 3, 0.5, 0.7, 2, obj_class="motorcycle")
    assert evt[0]["class"] == "motorcycle"


# ── TrackRegistry (occlusion-tolerant eviction) ──────────────────────────────

def test_registry_keeps_track_within_grace():
    r = TrackRegistry(grace_frames=3)
    r.mark_seen(0, 1, frame_idx=1)
    assert r.sweep(current_frame=2) == []      # 2-1=1 within grace
    assert r.sweep(current_frame=4) == []      # 4-1=3 still within grace (not >)


def test_registry_evicts_after_grace():
    r = TrackRegistry(grace_frames=3)
    r.mark_seen(0, 1, frame_idx=1)
    evicted = r.sweep(current_frame=5)         # 5-1=4 > 3
    assert evicted == [(0, 1)]
    assert len(r) == 0


def test_registry_occlusion_then_reappearance_survives():
    """A track seen, briefly gone, then re-seen must NOT be evicted."""
    r = TrackRegistry(grace_frames=3)
    r.mark_seen(0, 1, frame_idx=1)
    # gap of 1 frame, then re-seen at frame 2
    r.mark_seen(0, 1, frame_idx=2)
    assert r.sweep(current_frame=4) == []      # 4-2=2 within grace


# ── HeatmapAccumulator (windowed) ────────────────────────────────────────────

def test_heatmap_cells_and_reset():
    h = HeatmapAccumulator(rows=2, cols=2)
    h.update(0.1, 0.1)        # top-left cell
    h.update(0.9, 0.9)        # bottom-right cell
    grid = h.snapshot()
    assert grid[0][0] == 1
    assert grid[1][1] == 1
    assert h.total() == 2
    h.reset()
    assert h.total() == 0


def test_heatmap_clamps_edges():
    h = HeatmapAccumulator(rows=2, cols=2)
    h.update(1.0, 1.0)        # must clamp into last cell, not index out of range
    assert h.snapshot()[1][1] == 1


# ── StatsCollector ───────────────────────────────────────────────────────────

def test_stats_emits_after_interval():
    sc = StatsCollector(interval_s=10.0)
    sc._t0 = 1000.0
    sc.record(frames=100, objects=300, crossings=2)
    assert sc.maybe_emit(now=1005.0) is None         # before interval
    snap = sc.maybe_emit(now=1011.0)                 # after interval
    assert snap is not None
    assert snap["frames"] == 100
    assert snap["avg_objects_per_frame"] == 3.0
    assert snap["crossings"] == 2
    assert snap["fps"] > 0
    # counters reset after emit
    assert sc.maybe_emit(now=1012.0) is None


# ── load_lines ───────────────────────────────────────────────────────────────

def test_load_lines_parses_file(tmp_path):
    p = tmp_path / "lines.json"
    p.write_text(json.dumps({"lines": [
        {"line_id": "a", "x1": 0.0, "y1": 0.5, "x2": 1.0, "y2": 0.5},
    ]}))
    lines = load_lines(str(p))
    assert len(lines) == 1
    assert lines[0].line_id == "a"


def test_load_lines_missing_file_falls_back():
    lines = load_lines("/nonexistent/path/lines.json")
    assert len(lines) == 1
    assert lines[0].line_id == "default"
