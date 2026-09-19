import { useEffect, useRef } from "react";
import useStreamConnection from "../hooks/useStreamConnection";
import useVideoFps from "../hooks/useVideoFps";

// Plays a MediaMTX stream via WebRTC (WHEP), falling back to HLS; both retry until live.

export default function StreamPlayer({ name, style, objectFit = "contain", overlay, onLive, sourceType }) {
  const videoRef = useRef(null);
  const state = useStreamConnection(videoRef, name); // connecting | live-webrtc | live-hls
  const live = state.startsWith("live");
  const fps = useVideoFps(videoRef, live);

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
