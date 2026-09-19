import { useEffect, useState } from "react";
import Hls from "hls.js";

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

// Connects <video> to MediaMTX via WHEP, falling back to HLS, retrying until live.
export default function useStreamConnection(videoRef, name) {
  const [state, setState] = useState("connecting");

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

  return state;
}
