#!/usr/bin/env python3
"""
Pipeline wiring smoke-test — RUN INSIDE THE DEEPSTREAM CONTAINER.

Validates that the GStreamer pipeline in main.py constructs correctly:
element factories exist, all request pads (mux sink_N, tee, demux src_N) are
obtained, and every link succeeds.  It does NOT enter PLAYING, so it needs no
TensorRT engine and no GPU inference — it purely catches wiring bugs
(misnamed elements, bad pad templates, link failures).

Usage:
    docker exec -it deepstream python3 /app/../scripts/pipeline_smoke.py   # if mounted
    # or copy into /app and run:
    docker exec -it deepstream python3 /app/pipeline_smoke.py

Exit 0 = the pipeline built and linked cleanly for 1 and 3 sources.
"""

import sys
from argparse import Namespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "deepstream_app"))
sys.path.insert(0, "/app")  # when copied into the container's /app

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

from config import AppConfig  # noqa: E402
import main as pipeline_main   # noqa: E402


def build_only(sources, no_rtsp=True):
    cfg = AppConfig.from_env()
    args = Namespace(
        source=sources,
        stream_name=None,
        tracker="bytetrack",
        no_rtsp=no_rtsp,
        lines=str(Path(pipeline_main.LINES_CONFIG)),
    )
    # A no-op probe (we never reach PLAYING, so it never fires).
    probe = lambda pad, info, data: Gst.PadProbeReturn.OK  # noqa: E731
    p = pipeline_main.build_pipeline(args, cfg, probe)
    assert isinstance(p, Gst.Pipeline), "build_pipeline did not return a Gst.Pipeline"
    # Tear down without going to PLAYING.
    p.set_state(Gst.State.NULL)
    return p


def main():
    Gst.init(None)
    cases = [
        ("1 source, no-rtsp", ["file:///data/videos/walking.mp4"], True),
        ("3 sources, no-rtsp", ["file:///data/videos/walking.mp4"] * 3, True),
        ("1 source, with rtsp egress", ["file:///data/videos/walking.mp4"], False),
    ]
    ok = True
    for label, sources, no_rtsp in cases:
        try:
            build_only(sources, no_rtsp=no_rtsp)
            print(f"  [PASS] {label}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"  [FAIL] {label}: {exc}")
    print("=" * 48)
    print("  wiring smoke-test", "PASSED" if ok else "FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
