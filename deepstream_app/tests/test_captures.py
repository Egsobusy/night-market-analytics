"""Unit tests for the CaptureStore ring-buffer + throttle (no OpenCV needed)."""

from captures import CaptureStore


def test_throttle_blocks_rapid_captures():
    store = CaptureStore("/tmp/nm-test-unused", min_interval_s=0.5)
    assert store.ready("cam0", now=100.0)            # first is always allowed
    store.store("cam0", b"x", "a.jpg", now=100.0)
    assert not store.ready("cam0", now=100.2)        # too soon
    assert store.ready("cam0", now=100.6)            # enough time passed
    # other cameras are independent
    assert store.ready("cam1", now=100.2)


def test_ring_buffer_prunes_oldest(tmp_path):
    store = CaptureStore(str(tmp_path), max_per_cam=3, min_interval_s=0.0)
    paths = [store.store("cam0", b"data", f"{i}.jpg", now=float(i)) for i in range(5)]
    cam_dir = tmp_path / "cam0"
    remaining = sorted(p.name for p in cam_dir.glob("*.jpg"))
    assert remaining == ["2.jpg", "3.jpg", "4.jpg"]   # only newest 3 kept
    assert paths[0] == "cam0/0.jpg"                   # returns relative path


def test_store_writes_relative_path(tmp_path):
    store = CaptureStore(str(tmp_path), max_per_cam=10)
    rel = store.store("camX", b"hello", "shot.jpg")
    assert rel == "camX/shot.jpg"
    assert (tmp_path / "camX" / "shot.jpg").read_bytes() == b"hello"
