"""
Unit tests for the pyds-free analytics core.

Run (no GPU needed):
    cd deepstream_app && python -m pytest tests/ -v
"""

import json

import pytest

from analytics import (
    DEFAULT_THRESHOLDS,
    HeatmapAccumulator,
    LineCrossingTracker,
    StaticTrackSuppressor,
    StatsCollector,
    TrackRegistry,
    VirtualLine,
    build_lines_by_source,
    capture_streams_from,
    decide_object,
    lines_hash,
    load_lines,
    thresholds_from_settings,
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


def test_near_endpoint_crossing_still_counts():
    """Crossing just past the segment's end must still count."""
    short = VirtualLine("short", 0.4, 0.5, 0.6, 0.5)   # 20%-wide segment
    t = LineCrossingTracker([short])
    t.update(0, 1, 0.615, 0.3, frame_idx=1)  # just past P2 (x=0.6)
    assert len(t.update(0, 1, 0.615, 0.7, frame_idx=2)) == 1


def test_short_line_gets_absolute_endpoint_floor():
    """Absolute endpoint-slack floor applies to very short lines."""
    tiny = VirtualLine("tiny", 0.49, 0.5, 0.51, 0.5)   # 2%-wide segment
    t = LineCrossingTracker([tiny])
    t.update(0, 1, 0.525, 0.3, frame_idx=1)
    assert len(t.update(0, 1, 0.525, 0.7, frame_idx=2)) == 1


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


# ── Crossing debounce (anti re-count when a person loiters across the line) ────

def test_cooldown_suppresses_rapid_recross():
    """A track stepping back and forth within the cooldown counts once, not many."""
    t = LineCrossingTracker([CENTRE], cooldown_s=2.0)
    assert t.update(0, 1, 0.5, 0.3, frame_idx=1, timestamp=0.0) == []     # arm
    assert len(t.update(0, 1, 0.5, 0.7, frame_idx=2, timestamp=0.5)) == 1  # IN counts
    assert t.update(0, 1, 0.5, 0.3, frame_idx=3, timestamp=1.0) == []      # OUT debounced
    assert t.update(0, 1, 0.5, 0.7, frame_idx=4, timestamp=1.5) == []      # IN debounced
    assert t.counts_for(0)["centre"]["person"] == {"in": 1, "out": 0}


def test_cooldown_allows_recross_after_window():
    """A genuine later crossing (beyond cooldown) is still counted."""
    t = LineCrossingTracker([CENTRE], cooldown_s=2.0)
    t.update(0, 1, 0.5, 0.3, frame_idx=1, timestamp=0.0)
    assert len(t.update(0, 1, 0.5, 0.7, frame_idx=2, timestamp=0.5)) == 1   # IN
    # ...person leaves long after — well past the cooldown window
    assert len(t.update(0, 1, 0.5, 0.3, frame_idx=999, timestamp=120.0)) == 1  # OUT
    assert t.counts_for(0)["centre"]["person"] == {"in": 1, "out": 1}


def test_cooldown_zero_keeps_every_crossing():
    """cooldown_s=0 (default) is a no-op: each genuine crossing still counts."""
    t = LineCrossingTracker([CENTRE])  # default cooldown 0.0
    t.update(0, 1, 0.5, 0.3, frame_idx=1, timestamp=0.0)
    assert len(t.update(0, 1, 0.5, 0.7, frame_idx=2, timestamp=0.1)) == 1
    assert len(t.update(0, 1, 0.5, 0.3, frame_idx=3, timestamp=0.2)) == 1
    assert t.counts_for(0)["centre"]["person"] == {"in": 1, "out": 1}


def test_cooldown_is_per_track_and_line():
    """The debounce window of one track does not block a different track."""
    t = LineCrossingTracker([CENTRE], cooldown_s=2.0)
    t.update(0, 1, 0.5, 0.3, frame_idx=1, timestamp=0.0)
    assert len(t.update(0, 1, 0.5, 0.7, frame_idx=2, timestamp=0.1)) == 1   # track 1 IN
    t.update(0, 2, 0.5, 0.3, frame_idx=2, timestamp=0.2)
    assert len(t.update(0, 2, 0.5, 0.7, frame_idx=3, timestamp=0.3)) == 1   # track 2 IN, independent


# ── StaticTrackSuppressor ─────────────────────────────────────────────────────

def test_static_object_suppressed_after_dwell():
    """A track sitting on one spot past min_seconds is flagged static."""
    sup = StaticTrackSuppressor(radius=0.02, min_seconds=10.0)
    assert sup.update(0, 1, 0.4, 0.4, timestamp=0.0) is False   # first sighting: arm
    assert sup.update(0, 1, 0.405, 0.402, timestamp=5.0) is False  # within radius, not long enough
    assert sup.update(0, 1, 0.41, 0.40, timestamp=11.0) is True    # still put, dwell exceeded


def test_moving_track_never_suppressed():
    """A track that keeps moving re-anchors and is never flagged."""
    sup = StaticTrackSuppressor(radius=0.02, min_seconds=10.0)
    x = 0.1
    static = False
    for i in range(20):
        static = sup.update(0, 1, x, 0.5, timestamp=float(i * 3))
        x += 0.05   # moves well beyond the radius each step
    assert static is False


def test_static_then_moves_recovers():
    """Once a static track moves beyond the radius it stops being suppressed."""
    sup = StaticTrackSuppressor(radius=0.02, min_seconds=10.0)
    sup.update(0, 1, 0.4, 0.4, timestamp=0.0)
    assert sup.update(0, 1, 0.4, 0.4, timestamp=11.0) is True      # static
    assert sup.update(0, 1, 0.6, 0.6, timestamp=12.0) is False     # moved → re-armed
    assert sup.update(0, 1, 0.6, 0.6, timestamp=13.0) is False     # dwell timer restarted


def test_evict_clears_state():
    sup = StaticTrackSuppressor(radius=0.02, min_seconds=10.0)
    sup.update(0, 1, 0.4, 0.4, timestamp=0.0)
    assert len(sup) == 1
    sup.evict(0, 1)
    assert len(sup) == 0
    # after eviction the dwell timer starts fresh, so it's not instantly static
    assert sup.update(0, 1, 0.4, 0.4, timestamp=11.0) is False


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


# ── decide_object ─────────────────────────────────────────────────────────────

def _decide(**overrides):
    line = VirtualLine("l", 0.4, 0.5, 0.6, 0.5)
    kwargs = dict(
        obj_class="person", confidence=0.9, track_id=1, source_id=0, stream_name="cam0",
        rect_left=0.0, rect_top=0.0, rect_width=100.0, rect_height=200.0,
        frame_w=1000, frame_h=1000, batch_idx=1,
        thresholds={}, crossing=LineCrossingTracker([line]), heatmap=HeatmapAccumulator(),
        registry=TrackRegistry(), suppressor=None,
        capture_faces=False, face_min_width_px=0, already_face_sampled=False, publish_bbox=False,
    )
    kwargs.update(overrides)
    return decide_object(**kwargs), kwargs


def test_decide_object_drops_below_threshold_without_touching_trackers():
    d, k = _decide(confidence=0.2, thresholds={"person": 0.5})
    assert d.drop is True
    assert d.crossing_events == []
    assert k["heatmap"].total() == 0
    assert len(k["registry"]) == 0


def test_decide_object_keeps_object_at_or_above_threshold():
    d, _ = _decide(confidence=0.5, thresholds={"person": 0.5})
    assert d.drop is False


def test_decide_object_negative_confidence_shadow_track_kept():
    d, _ = _decide(confidence=-1.0, thresholds={"person": 0.5})
    assert d.drop is False


def test_decide_object_suppressed_static_track_dropped():
    suppressor = StaticTrackSuppressor(radius=0.5, min_seconds=0.0)
    d, _ = _decide(suppressor=suppressor, rect_left=0, rect_top=0, rect_width=1, rect_height=1)
    # First observation always arms the suppressor (not yet dwelled) — not dropped.
    assert d.drop is False
    d2, k2 = _decide(suppressor=suppressor, rect_left=0, rect_top=0, rect_width=1, rect_height=1)
    assert d2.drop is True
    assert len(k2["registry"]) == 0  # dropped object never reaches registry.mark_seen


def test_decide_object_updates_heatmap_crossing_and_registry():
    d, k = _decide(rect_left=450, rect_top=450, rect_width=100, rect_height=100, batch_idx=7)
    assert d.drop is False
    assert k["heatmap"].total() == 1
    assert len(k["registry"]) == 1


def test_decide_object_face_harvest_candidate_only_for_wide_unsampled_person():
    d, _ = _decide(capture_faces=True, face_min_width_px=50, rect_width=100, rect_height=50)
    assert d.face_harvest_candidate == (100 * 50, 1, (0.0, 0.0, 100.0, 50.0))

    d_narrow, _ = _decide(capture_faces=True, face_min_width_px=200, rect_width=100)
    assert d_narrow.face_harvest_candidate is None

    d_car, _ = _decide(capture_faces=True, obj_class="car", face_min_width_px=50, rect_width=100)
    assert d_car.face_harvest_candidate is None

    d_seen, _ = _decide(capture_faces=True, face_min_width_px=50, rect_width=100, already_face_sampled=True)
    assert d_seen.face_harvest_candidate is None


def test_decide_object_analytics_entry_only_when_publishing():
    d_off, _ = _decide(publish_bbox=False)
    assert d_off.analytics_entry is None

    d_on, _ = _decide(publish_bbox=True, rect_left=1, rect_top=2, rect_width=3, rect_height=4)
    assert d_on.analytics_entry == {
        "sensor_id": "cam0", "object_id": 1,
        "bbox": {"topleftx": 1.0, "toplefty": 2.0, "bottomrightx": 4.0, "bottomrighty": 6.0},
    }


def test_decide_object_reports_crossing_events_from_shared_tracker():
    line = VirtualLine("l", 0.4, 0.5, 0.6, 0.5)   # x in [0.4, 0.6] at y=0.5
    tracker = LineCrossingTracker([line])
    heatmap, registry = HeatmapAccumulator(), TrackRegistry()
    # norm_x = (450 + 100*0.5) / 1000 = 0.5 — within the drawn segment span.
    d1, _ = _decide(crossing=tracker, heatmap=heatmap, registry=registry,
                     rect_left=450, rect_top=300, rect_width=100, rect_height=0, batch_idx=1)
    assert d1.crossing_events == []
    d2, _ = _decide(crossing=tracker, heatmap=heatmap, registry=registry,
                     rect_left=450, rect_top=700, rect_width=100, rect_height=0, batch_idx=2)
    assert len(d2.crossing_events) == 1
    assert d2.crossing_events[0]["direction"] == "in"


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


# ── Backend sync (build_lines_by_source / lines_hash / capture_streams_from /
#    thresholds_from_settings) ─────────────────────────────────────────────────

CAMERAS = [
    {"name": "cam0", "capture": True, "lines": [
        {"line_id": "a", "x1": 0.0, "y1": 0.5, "x2": 1.0, "y2": 0.5},
    ]},
    {"name": "cam1", "capture": False, "lines": []},
]


def test_build_lines_by_source_maps_by_stream_index():
    result = build_lines_by_source(CAMERAS, ["cam0", "cam1"])
    assert result[0][0].line_id == "a"
    assert result[1] == []


def test_build_lines_by_source_skips_unknown_stream():
    result = build_lines_by_source(CAMERAS, ["cam0", "cam_missing"])
    assert 0 in result and 1 not in result


def test_lines_hash_stable_and_sensitive_to_change():
    a = build_lines_by_source(CAMERAS, ["cam0"])
    b = build_lines_by_source(CAMERAS, ["cam0"])
    assert lines_hash(a) == lines_hash(b)          # same input, same hash
    moved = [{**CAMERAS[0], "lines": [
        {"line_id": "a", "x1": 0.1, "y1": 0.5, "x2": 1.0, "y2": 0.5},
    ]}]
    c = build_lines_by_source(moved, ["cam0"])
    assert lines_hash(a) != lines_hash(c)           # moved endpoint, different hash


def test_capture_streams_from_defaults_to_enabled():
    assert capture_streams_from(CAMERAS) == {"cam0"}
    assert capture_streams_from([{"name": "cam2"}]) == {"cam2"}  # missing key defaults True


def test_thresholds_from_settings_falls_back_to_defaults():
    got = thresholds_from_settings({"thr_person": 0.6})
    assert got["person"] == 0.6
    assert got["car"] == DEFAULT_THRESHOLDS["car"]
    assert got["motorcycle"] == DEFAULT_THRESHOLDS["motorcycle"]
