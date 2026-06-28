#!/usr/bin/env python3
"""
Crossing snapshot capture — proof images for each counted line crossing.

When the analytics probe confirms a crossing, ``annotate_crossing`` crops the
region around the object, draws the bounding box + the counting line + an
IN/OUT label, and ``CaptureStore`` writes it to the shared ``/captures`` volume
with a bounded ring-buffer per camera so the disk never fills.

``CaptureStore`` is free of OpenCV/pyds so it can be unit-tested; the drawing
function imports cv2 lazily (only the edge container needs it).
"""

from __future__ import annotations

import logging
import time
from collections import deque
from pathlib import Path
from typing import Deque, Dict, Optional, Tuple

log = logging.getLogger("captures")

# BGR colours (OpenCV order)
_COL_IN = (90, 200, 90)      # green
_COL_OUT = (70, 70, 240)     # red
_COL_LINE = (247, 142, 79)   # #4f8ef7
_COL_TEXT = (255, 255, 255)


def annotate_crossing(
    frame_bgr,
    bbox_xywh: Tuple[float, float, float, float],
    line_p1: Tuple[float, float],
    line_p2: Tuple[float, float],
    direction: str,
    label: str,
    pad_frac: float = 0.6,
):
    """Crop around the object and draw the bbox, the crossed line and a label.

    All coordinates are in pixels of ``frame_bgr`` (the muxer-resolution frame).
    Returns an annotated BGR crop (numpy array) ready for ``cv2.imencode``.
    """
    import cv2  # lazy — only the edge container has OpenCV
    import numpy as np

    h, w = frame_bgr.shape[:2]
    left, top, bw, bh = bbox_xywh
    pad_x = max(48.0, bw * pad_frac)
    pad_y = max(48.0, bh * pad_frac)
    x0 = int(max(0, left - pad_x))
    y0 = int(max(0, top - pad_y))
    x1 = int(min(w, left + bw + pad_x))
    y1 = int(min(h, top + bh + pad_y))
    if x1 <= x0 or y1 <= y0:
        return None

    crop = np.ascontiguousarray(frame_bgr[y0:y1, x0:x1])
    colour = _COL_IN if direction == "in" else _COL_OUT

    # Counting line (clipped to the crop by cv2)
    cv2.line(crop, (int(line_p1[0] - x0), int(line_p1[1] - y0)),
             (int(line_p2[0] - x0), int(line_p2[1] - y0)), _COL_LINE, 2)
    # Object bounding box
    cv2.rectangle(crop, (int(left - x0), int(top - y0)),
                  (int(left + bw - x0), int(top + bh - y0)), colour, 2)

    # Label banner
    txt = f"{direction.upper()}  {label}"
    (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
    cv2.rectangle(crop, (0, 0), (tw + 12, th + 12), (0, 0, 0), -1)
    cv2.putText(crop, txt, (6, th + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA)
    return crop


def crop_person(
    frame_bgr,
    bbox_xywh: Tuple[float, float, float, float],
    pad_frac: float = 0.15,
):
    """Return a clean (un-annotated) crop around the object bbox for demographics.

    Unlike ``annotate_crossing`` this draws nothing on the crop — the downstream
    face detector needs pixels free of overlaid lines/boxes. A small padding is
    added so the head (and hence the face) is not clipped at the bbox edge.
    Coordinates are in pixels of ``frame_bgr`` (the muxer-resolution frame).
    """
    import numpy as np  # lazy — only the edge container has numpy

    h, w = frame_bgr.shape[:2]
    left, top, bw, bh = bbox_xywh
    pad_x = bw * pad_frac
    pad_y = bh * pad_frac
    x0 = int(max(0, left - pad_x))
    y0 = int(max(0, top - pad_y))
    x1 = int(min(w, left + bw + pad_x))
    y1 = int(min(h, top + bh + pad_y))
    if x1 <= x0 or y1 <= y0:
        return None
    return np.ascontiguousarray(frame_bgr[y0:y1, x0:x1])


class CaptureStore:
    """Bounded, throttled JPEG writer — one ring buffer per camera."""

    def __init__(self, root: str, max_per_cam: int = 200, min_interval_s: float = 0.25) -> None:
        self.root = Path(root)
        self.max_per_cam = max_per_cam
        self.min_interval_s = min_interval_s
        self._last_ts: Dict[str, float] = {}
        self._files: Dict[str, Deque[Path]] = {}
        self._seed_existing()

    def _seed_existing(self) -> None:
        """Adopt files already on disk (across restarts) so pruning stays bounded."""
        if not self.root.exists():
            return
        for cam_dir in self.root.iterdir():
            if cam_dir.is_dir():
                files = sorted(cam_dir.glob("*.jpg"), key=lambda p: p.stat().st_mtime)
                self._files[cam_dir.name] = deque(files)
                self._prune(cam_dir.name)

    def ready(self, stream: str, now: Optional[float] = None) -> bool:
        """Throttle: True if enough time has passed since this camera's last capture."""
        t = time.time() if now is None else now
        return (t - self._last_ts.get(stream, 0.0)) >= self.min_interval_s

    def store(self, stream: str, jpeg_bytes: bytes, basename: str, now: Optional[float] = None) -> str:
        """Write a JPEG, prune the camera's ring buffer, return the path relative to root."""
        t = time.time() if now is None else now
        cam_dir = self.root / stream
        cam_dir.mkdir(parents=True, exist_ok=True)
        path = cam_dir / basename
        path.write_bytes(jpeg_bytes)
        self._last_ts[stream] = t
        self._files.setdefault(stream, deque()).append(path)
        self._prune(stream)
        return f"{stream}/{basename}"

    def _prune(self, stream: str) -> None:
        dq = self._files.get(stream)
        if dq is None:
            return
        while len(dq) > self.max_per_cam:
            old = dq.popleft()
            try:
                old.unlink()
            except OSError:
                pass
