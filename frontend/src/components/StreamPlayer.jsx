import { useEffect, useRef, useState } from "react";
import Hls from "hls.js";

// Plays a MediaMTX stream via WebRTC (WHEP), falling back to HLS; both retry until live.

const WHEP_BASE = `http://${window.location.hostname}:8889`;
const HLS_BASE  = `http://${window.location.hostname}:8888`;
const RETRY_MS  = 4000;

async function startWhep(video, name, aborted) {
  const pc = new RTCPeerConnection();
  pc.addTransceiver("video", { direction: "recvonly" });
  pc.ontrack = (e) => { video.srcObject = e.streams[0]; };

  const offer = await pc.createOffer();
  await pc.setLocalDescription(offer);
  // MediaMTX accepts non-trickle: wait briefly for ICE gathering.
  await new Promise((res) => {
    if (pc.iceGatheringState === "complete") return res();
    const onChange = () => { if (pc.iceGatheringState === "complete") res(); };
    pc.addEventListener("icegatheringstatechange", onChange);
    setTimeout(res, 800);
  });
  if (aborted()) { pc.close(); throw new Error("aborted"); }

  const resp = await fetch(`${WHEP_BASE}/${name}/whep`, {
    method: "POST",
    headers: { "Content-Type": "application/sdp" },
    body: pc.localDescription.sdp,
  });
  if (!resp.ok) { pc.close(); throw new Error(`WHEP ${resp.status}`); }
  const answer = await resp.text();
  await pc.setRemoteDescription({ type: "answer", sdp: answer });
  return pc;
}

export default function StreamPlayer({ name, style, objectFit = "contain", overlay, onLive, sourceType }) {
  const videoRef = useRef(null);
  const [state, setState] = useState("connecting"); // connecting | live-webrtc | live-hls
  const [fps, setFps] = useState(null);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || !name) return;
    let dead = false;
    let pc = null;
    let hls = null;
    let retryTimer = null;
    setState("connecting");

    const cleanupTransports = () => {
      if (pc)  { try { pc.close(); }   catch { /* noop */ } pc = null; }
      if (hls) { try { hls.destroy(); } catch { /* noop */ } hls = null; }
      video.srcObject = null;
      video.removeAttribute("src");
    };

    const scheduleRetry = () => {
      if (dead) return;
      cleanupTransports();
      setState("connecting");
      retryTimer = setTimeout(connect, RETRY_MS);
    };

    const tryHls = () => {
      if (dead) return;
      if (!Hls.isSupported()) { scheduleRetry(); return; }
      hls = new Hls({
        lowLatencyMode: true,
        backBufferLength: 0,
        maxBufferLength: 4,
        liveSyncDuration: 1.5,
        liveMaxLatencyDuration: 5,
      });
      hls.on(Hls.Events.MANIFEST_PARSED, () => {
        video.play().catch(() => {});
        setState("live-hls");
      });
      hls.on(Hls.Events.ERROR, (_e, data) => {
        if (data.fatal) scheduleRetry();
      });
      hls.loadSource(`${HLS_BASE}/${name}/index.m3u8`);
      hls.attachMedia(video);
    };

    const connect = async () => {
      if (dead) return;
      try {
        pc = await startWhep(video, name, () => dead);
        if (dead) { cleanupTransports(); return; }
        pc.onconnectionstatechange = () => {
          if (["failed", "disconnected", "closed"].includes(pc?.connectionState)) {
            scheduleRetry();
          }
        };
        video.play().catch(() => {});
        setState("live-webrtc");
      } catch {
        if (!dead) tryHls();
      }
    };

    connect();
    return () => {
      dead = true;
      clearTimeout(retryTimer);
      cleanupTransports();
    };
  }, [name]);

  const live = state.startsWith("live");
  useEffect(() => { onLive?.(live); }, [live, onLive]);

  // Measure the actual rendered frame rate off the decoded video element —
  // reflects what's really arriving, not a config value.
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
  }, [live, name]);

  return (
    <div style={{ ...style, position: "relative", background: "#000", overflow: "hidden" }}>
      <video
        ref={videoRef}
        muted
        playsInline
        autoPlay
        style={{ width: "100%", height: "100%", objectFit, display: "block" }}
      />
      {live && overlay}
      {!live && (
        <div style={s.noSignal}>
          <svg width="28" height="28" viewBox="0 0 28 28" fill="none">
            <rect x="3" y="6" width="18" height="14" rx="2" stroke="#4a5568" strokeWidth="1.5" />
            <polyline points="21,11 25,9 25,19 21,17" stroke="#4a5568" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span style={s.noSignalText}>Connecting…</span>
        </div>
      )}
      {live && (
        <span style={{ ...s.liveDot, color: sourceType === "file" ? "var(--success)" : "var(--danger)" }}>
          {sourceType !== "file" && <span style={s.livePulse} />}
          {sourceType === "file" ? "VIDEO" : "LIVE"}{state === "live-hls" ? " · HLS" : ""}
        </span>
      )}
      {live && fps != null && (
        <span style={s.fpsBadge}>{fps.toFixed(0)} FPS</span>
      )}
    </div>
  );
}

const s = {
  noSignal: {
    position: "absolute", inset: 0, display: "flex", flexDirection: "column",
    alignItems: "center", justifyContent: "center", background: "var(--bg-card)",
  },
  noSignalText: { fontSize: 11, color: "var(--text-muted)", marginTop: 6 },
  liveDot: {
    position: "absolute", top: 8, left: 8,
    display: "flex", alignItems: "center", gap: 5,
    background: "rgba(0,0,0,0.6)", borderRadius: 4, padding: "2px 6px",
    fontSize: 10, fontWeight: 700, color: "var(--danger)", letterSpacing: "0.05em",
    zIndex: 2,
  },
  livePulse: { width: 6, height: 6, borderRadius: "50%", background: "var(--danger)", display: "inline-block" },
  fpsBadge: {
    position: "absolute", top: 30, right: 8,
    background: "rgba(0,0,0,0.6)", borderRadius: 4, padding: "2px 6px",
    fontSize: 10, fontWeight: 700, color: "var(--text-muted)", letterSpacing: "0.05em",
    zIndex: 2,
  },
};
