import { useEffect, useRef, useState } from "react";
import Hls from "hls.js";

/**
 * StreamPlayer — plays a MediaMTX stream with the lowest latency available.
 *
 * Strategy:
 *   1. WebRTC (WHEP, port 8889) — sub-second latency, no segment loading errors.
 *   2. HLS (port 8888) fallback when WebRTC fails (e.g. blocked UDP).
 * Both paths retry automatically until the stream comes up, so a player opened
 * before the pipeline finishes TRT warmup recovers by itself.
 */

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

export default function StreamPlayer({ name, style, objectFit = "contain", overlay, onLive }) {
  const videoRef = useRef(null);
  const [state, setState] = useState("connecting"); // connecting | live-webrtc | live-hls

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
        <span style={s.liveDot}>
          <span style={s.livePulse} />
          LIVE{state === "live-hls" ? " · HLS" : ""}
        </span>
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
};
