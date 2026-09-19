import { useEffect, useState } from "react";

// Measures rendered frame rate off a decoded <video> element; null when not live.
export default function useVideoFps(videoRef, live) {
  const [fps, setFps] = useState(null);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || !live || typeof video.requestVideoFrameCallback !== "function") {
      setFps(null);
      return;
    }
    let cancelled = false;
    let handle = null;
    let count = 0;
    let windowStart = performance.now();

    const tick = () => {
      if (cancelled) return;
      count += 1;
      const elapsed = performance.now() - windowStart;
      if (elapsed >= 1000) {
        setFps(count / (elapsed / 1000));
        count = 0;
        windowStart = performance.now();
      }
      handle = video.requestVideoFrameCallback(tick);
    };
    handle = video.requestVideoFrameCallback(tick);

    return () => {
      cancelled = true;
      if (handle != null) video.cancelVideoFrameCallback(handle);
      setFps(null);
    };
  }, [live]);

  return fps;
}
