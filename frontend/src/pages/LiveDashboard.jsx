import { useEffect, useRef, useState } from "react";
import Hls from "hls.js";

const HLS_URL  = "http://localhost:8888/cam0/index.m3u8";
const MAX_LOGS = 120;

function VideoPlayer({ src }) {
  const videoRef = useRef(null);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    if (Hls.isSupported()) {
      const hls = new Hls({ lowLatencyMode: true });
      hls.loadSource(src);
      hls.attachMedia(video);
      hls.on(Hls.Events.MANIFEST_PARSED, () => video.play().catch(() => {}));
      return () => hls.destroy();
    } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
      video.src = src;
      video.addEventListener("loadedmetadata", () => video.play().catch(() => {}));
    }
  }, [src]);

  return (
    <video
      ref={videoRef}
      muted
      playsInline
      style={{ width: "100%", height: "100%", objectFit: "contain", background: "#000" }}
    />
  );
}

function Ticker({ logs }) {
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [logs]);

  return (
    <div style={styles.ticker}>
      <div style={styles.tickerHeader}>
        <span>Event Log</span>
        <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>{logs.length} events</span>
      </div>
      <div style={styles.tickerBody}>
        {logs.map((entry, i) => (
          <div key={i} style={styles.tickerRow}>
            <span style={styles.tickerTime}>{entry.time}</span>
            <span
              style={{
                ...styles.tickerBadge,
                background: entry.direction === "in" ? "#1a3327" : "#3b1a1a",
                color: entry.direction === "in" ? "var(--success)" : "var(--danger)",
              }}
            >
              {entry.direction === "in" ? "IN" : "OUT"}
            </span>
            <span style={{ color: "var(--text-sec)" }}>
              line <strong style={{ color: "var(--text-pri)" }}>{entry.line}</strong>
              &nbsp;·&nbsp;src <strong style={{ color: "var(--text-pri)" }}>{entry.src}</strong>
            </span>
          </div>
        ))}
        <div ref={endRef} />
      </div>
    </div>
  );
}

function StatCard({ label, value, color }) {
  return (
    <div className="card" style={{ textAlign: "center", flex: 1 }}>
      <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em", marginBottom: 6 }}>
        {label}
      </div>
      <div style={{ fontSize: 32, fontWeight: 700, color: color || "var(--text-pri)", fontFamily: "var(--font-mono)" }}>
        {value}
      </div>
    </div>
  );
}

export default function LiveDashboard({ wsMsg }) {
  const [logs, setLogs]   = useState([]);
  const [counts, setCounts] = useState({ in: 0, out: 0 });

  useEffect(() => {
    if (!wsMsg || wsMsg.type !== "crossing") return;
    const d = wsMsg.data;
    const ts = new Date().toLocaleTimeString("en-US", { hour12: false });

    setLogs((prev) => {
      const next = [...prev, { time: ts, direction: d.direction, line: d.line_id, src: d.stream_id }];
      return next.length > MAX_LOGS ? next.slice(-MAX_LOGS) : next;
    });

    setCounts((prev) => ({
      in:  prev.in  + (d.direction === "in"  ? 1 : 0),
      out: prev.out + (d.direction === "out" ? 1 : 0),
    }));
  }, [wsMsg]);

  return (
    <div style={styles.page}>
      <div style={styles.videoCard} className="card">
        <VideoPlayer src={HLS_URL} />
      </div>

      <div style={styles.sidebar}>
        <div style={styles.stats}>
          <StatCard label="Total IN"      value={counts.in}                 color="var(--success)" />
          <StatCard label="Total OUT"     value={counts.out}                color="var(--danger)"  />
          <StatCard label="Net Occupancy" value={counts.in - counts.out}    color="var(--accent)"  />
        </div>
        <Ticker logs={logs} />
      </div>
    </div>
  );
}

const styles = {
  page: {
    display: "flex",
    gap: 16,
    padding: 16,
    height: "calc(100vh - 52px)",
    overflow: "hidden",
  },
  videoCard: {
    flex: "0 0 70%",
    padding: 0,
    overflow: "hidden",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
  },
  sidebar: {
    flex: 1,
    display: "flex",
    flexDirection: "column",
    gap: 12,
    overflow: "hidden",
  },
  stats: { display: "flex", gap: 8 },
  ticker: {
    flex: 1,
    display: "flex",
    flexDirection: "column",
    background: "var(--bg-card)",
    border: "1px solid var(--border)",
    borderRadius: 8,
    overflow: "hidden",
  },
  tickerHeader: {
    display: "flex",
    justifyContent: "space-between",
    padding: "10px 14px",
    borderBottom: "1px solid var(--border)",
    fontWeight: 600,
    fontSize: 12,
    textTransform: "uppercase",
    letterSpacing: "0.07em",
    color: "var(--text-sec)",
  },
  tickerBody: {
    flex: 1,
    overflowY: "auto",
    padding: "6px 0",
    fontFamily: "var(--font-mono)",
    fontSize: 12,
  },
  tickerRow: {
    display: "flex",
    alignItems: "center",
    gap: 8,
    padding: "3px 14px",
  },
  tickerTime: { color: "var(--text-muted)", minWidth: 72 },
  tickerBadge: {
    borderRadius: 4,
    padding: "1px 6px",
    fontWeight: 700,
    fontSize: 10,
    letterSpacing: "0.06em",
    minWidth: 28,
    textAlign: "center",
  },
};
