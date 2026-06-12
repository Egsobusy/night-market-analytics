import { useEffect, useRef, useState } from "react";
import { fetchCameras, fetchCameraLines, fetchTrafficSummary } from "../api/http";
import StreamPlayer from "../components/StreamPlayer";
import LineOverlay from "../components/LineOverlay";

const MAX_LOGS  = 200;
const GRID_ROWS = 36;
const GRID_COLS = 64;
const DECAY     = 0.92;

// ── Heatmap helpers ───────────────────────────────────────────────────────────

const COLORMAP = [
  [0.00, [  5,   5,  20]],
  [0.15, [  0,  60, 200]],
  [0.35, [  0, 200, 220]],
  [0.55, [ 50, 220,  50]],
  [0.75, [230, 210,   0]],
  [1.00, [220,  30,  20]],
];
function lerp(t, stops) {
  t = Math.max(0, Math.min(1, t));
  for (let i = 1; i < stops.length; i++) {
    if (t <= stops[i][0]) {
      const p = stops[i - 1], c = stops[i];
      const f = (t - p[0]) / (c[0] - p[0]);
      return [p[1][0] + f * (c[1][0] - p[1][0]), p[1][1] + f * (c[1][1] - p[1][1]), p[1][2] + f * (c[1][2] - p[1][2])].map(Math.round);
    }
  }
  return stops[stops.length - 1][1];
}
function drawHeatmap(canvas, grid, maxVal) {
  if (!canvas || !grid) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  const cW = W / GRID_COLS, cH = H / GRID_ROWS;
  const norm = maxVal > 0 ? maxVal : 1;
  ctx.clearRect(0, 0, W, H);
  for (let r = 0; r < GRID_ROWS; r++) {
    for (let c = 0; c < GRID_COLS; c++) {
      const val = (grid[r]?.[c] ?? 0) / norm;
      if (val < 0.01) continue;
      const [R, G, B] = lerp(val, COLORMAP);
      ctx.globalAlpha = Math.min(0.9, 0.15 + val * 0.75);
      ctx.fillStyle = `rgb(${R},${G},${B})`;
      ctx.fillRect(c * cW, r * cH, cW + 0.5, cH + 0.5);
    }
  }
  ctx.globalAlpha = 1;
}

// ── HeatmapPanel ──────────────────────────────────────────────────────────────

function HeatmapPanel({ wsMsg }) {
  const canvasRef    = useRef(null);
  const containerRef = useRef(null);
  const gridRef      = useRef(null);
  const rafRef       = useRef(null);
  const [stats, setStats] = useState({ peak: 0 });

  useEffect(() => {
    gridRef.current = Array.from({ length: GRID_ROWS }, () => new Float32Array(GRID_COLS));
  }, []);

  useEffect(() => {
    if (!wsMsg || wsMsg.type !== "heatmap") return;
    const incoming = wsMsg.data;
    if (!Array.isArray(incoming) || !Array.isArray(incoming[0])) return;
    const grid = gridRef.current;
    if (!grid) return;
    for (let r = 0; r < Math.min(GRID_ROWS, incoming.length); r++)
      for (let c = 0; c < Math.min(GRID_COLS, incoming[r].length); c++)
        grid[r][c] = Math.max(grid[r][c], incoming[r][c] ?? 0);
  }, [wsMsg]);

  useEffect(() => {
    let frame = 0;
    const loop = () => {
      const grid = gridRef.current;
      if (grid) {
        let peak = 0;
        for (let r = 0; r < GRID_ROWS; r++)
          for (let c = 0; c < GRID_COLS; c++) {
            grid[r][c] *= DECAY;
            if (grid[r][c] < 0.5) grid[r][c] = 0;
            if (grid[r][c] > peak) peak = grid[r][c];
          }
        if (frame % 2 === 0) {
          drawHeatmap(canvasRef.current, grid, peak);
          setStats({ peak: Math.round(peak) });
        }
      }
      frame++;
      rafRef.current = requestAnimationFrame(loop);
    };
    rafRef.current = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(rafRef.current);
  }, []);

  useEffect(() => {
    const resize = () => {
      const el = containerRef.current, c = canvasRef.current;
      if (!el || !c) return;
      c.width = el.clientWidth;
      c.height = el.clientHeight;
    };
    resize();
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);

  return (
    <div style={s.heatPage}>
      <div style={s.heatHeader}>
        <span style={s.heatTitle}>Crowd Density Heatmap</span>
        <span style={s.heatSub}>{GRID_ROWS}×{GRID_COLS} · peak: <strong>{stats.peak}</strong></span>
      </div>
      <div ref={containerRef} style={s.heatCanvas}>
        <canvas ref={canvasRef} style={{ display: "block", width: "100%", height: "100%" }} />
        <div style={s.gridOverlay} />
      </div>
    </div>
  );
}

// ── CameraTile ────────────────────────────────────────────────────────────────

function CameraTile({ camera, counts, lines, lineCounts, onClick }) {
  const [hover, setHover] = useState(false);
  const n = counts || { in: 0, out: 0 };

  return (
    <div
      style={{ ...s.tile, borderColor: hover ? "var(--accent)" : "var(--border)" }}
      onClick={onClick}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
    >
      <StreamPlayer
        name={camera.name}
        style={s.tileVideo}
        objectFit="fill"
        overlay={<LineOverlay lines={lines} camId={camera.name} counts={lineCounts} />}
      />
      <div style={s.tileBar}>
        <span style={s.tileName}>{camera.name}</span>
        <div style={s.tileCounts}>
          <span style={{ color: "var(--success)", fontSize: 11 }}>↑{n.in}</span>
          <span style={{ color: "var(--danger)", fontSize: 11 }}>↓{n.out}</span>
          <span style={{ color: "var(--accent)", fontSize: 11 }}>={n.in - n.out}</span>
        </div>
      </div>
    </div>
  );
}

// ── StatCard + EventLog ───────────────────────────────────────────────────────

function StatCard({ label, value, color }) {
  return (
    <div className="card" style={s.stat}>
      <div style={s.statLabel}>{label}</div>
      <div style={{ ...s.statVal, color: color || "var(--text-pri)" }}>{value}</div>
    </div>
  );
}

function EventLog({ logs }) {
  const endRef = useRef(null);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [logs]);
  return (
    <div style={s.log}>
      <div style={s.logHeader}>
        Event Log
        <span style={{ fontWeight: 400, color: "var(--text-muted)" }}>{logs.length}</span>
      </div>
      <div style={s.logBody}>
        {logs.length === 0 && <div style={s.logEmpty}>Waiting for events…</div>}
        {logs.map((e, i) => (
          <div key={i} style={s.logRow}>
            <span style={s.logTime}>{e.time}</span>
            <span style={{ ...s.logBadge, background: e.direction === "in" ? "#1a3327" : "#3b1a1a", color: e.direction === "in" ? "var(--success)" : "var(--danger)" }}>
              {e.direction === "in" ? "IN" : "OUT"}
            </span>
            <span style={{ color: "var(--text-sec)", fontSize: 11 }}>
              {e.line} · <strong style={{ color: "var(--text-pri)" }}>{e.src}</strong>
            </span>
          </div>
        ))}
        <div ref={endRef} />
      </div>
    </div>
  );
}

// ── Main ──────────────────────────────────────────────────────────────────────

export default function LiveDashboard({ wsMsg }) {
  const [cameras, setCameras]   = useState([]);
  const [camLines, setCamLines] = useState({});   // { camName: [lines] }
  const [selected, setSelected] = useState(null);
  const [tab, setTab]           = useState("live");
  const [logs, setLogs]         = useState([]);
  const [perCam, setPerCam]     = useState({});
  const [perLine, setPerLine]   = useState({});   // { "cam:line": {in, out} }

  // Load cameras + their lines; seed today's totals from the database so the
  // counters survive page reloads instead of starting at zero.
  useEffect(() => {
    fetchCameras().then(r => {
      setCameras(r.data);
      r.data.forEach(cam => {
        fetchCameraLines(cam.id)
          .then(lr => setCamLines(prev => ({ ...prev, [cam.name]: lr.data })))
          .catch(() => {});
      });
    }).catch(() => {});
    fetchTrafficSummary({ hours: 24 }).then(r => {
      const seeded = {};
      r.data.forEach(row => { seeded[row.stream_id] = { in: row.in, out: row.out }; });
      setPerCam(seeded);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (!wsMsg || wsMsg.type !== "crossing") return;
    const d = wsMsg.data;
    const ts = new Date().toLocaleTimeString("en-US", { hour12: false });
    const entry = { time: ts, direction: d.direction, line: d.line_id, src: d.stream_id };
    setLogs(prev => { const next = [...prev, entry]; return next.length > MAX_LOGS ? next.slice(-MAX_LOGS) : next; });
    setPerCam(prev => {
      const cur = prev[d.stream_id] || { in: 0, out: 0 };
      return { ...prev, [d.stream_id]: { in: cur.in + (d.direction === "in" ? 1 : 0), out: cur.out + (d.direction === "out" ? 1 : 0) } };
    });
    setPerLine(prev => {
      const key = `${d.stream_id}:${d.line_id}`;
      const cur = prev[key] || { in: 0, out: 0 };
      return { ...prev, [key]: { in: cur.in + (d.direction === "in" ? 1 : 0), out: cur.out + (d.direction === "out" ? 1 : 0) } };
    });
  }, [wsMsg]);

  // {line_id: {in, out}} for one camera — feeds the per-line overlay labels
  const lineCountsFor = (camName) => {
    const out = {};
    Object.entries(perLine).forEach(([key, val]) => {
      if (key.startsWith(`${camName}:`)) out[key.slice(camName.length + 1)] = val;
    });
    return out;
  };

  const totalIn  = Object.values(perCam).reduce((a, c) => a + c.in,  0);
  const totalOut = Object.values(perCam).reduce((a, c) => a + c.out, 0);

  const TabBar = () => (
    <div style={s.tabBar}>
      <button style={{ ...s.tabBtn, ...(tab === "live"    ? s.tabActive : {}) }} onClick={() => { setTab("live");    setSelected(null); }}>Live Cameras</button>
      <button style={{ ...s.tabBtn, ...(tab === "heatmap" ? s.tabActive : {}) }} onClick={() => { setTab("heatmap"); setSelected(null); }}>Heatmap</button>
      {tab === "live" && (
        <div style={s.totalRow}>
          <span style={{ color: "var(--success)" }}>↑ {totalIn}</span>
          <span style={{ color: "var(--danger)" }}>↓ {totalOut}</span>
          <span style={{ color: "var(--accent)" }}>Net {totalIn - totalOut}</span>
        </div>
      )}
    </div>
  );

  if (tab === "heatmap") {
    return (
      <div style={s.page}>
        <TabBar />
        <HeatmapPanel wsMsg={wsMsg} />
      </div>
    );
  }

  if (cameras.length === 0) {
    return (
      <div style={s.page}>
        <TabBar />
        <div style={s.empty}>
          <svg width="40" height="40" viewBox="0 0 40 40" fill="none">
            <rect x="3" y="8" width="26" height="20" rx="3" stroke="var(--text-muted)" strokeWidth="1.5" />
            <polyline points="29,16 37,12 37,28 29,24" stroke="var(--text-muted)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <div style={s.emptyTitle}>No cameras configured</div>
          <div style={s.emptySub}>Go to <strong>Management → Cameras</strong> to add your first camera.</div>
        </div>
      </div>
    );
  }

  // ── Detail view ─────────────────────────────────────────────────────────────
  if (selected) {
    const camLogs   = logs.filter(l => l.src === selected.name);
    const camCounts = perCam[selected.name] || { in: 0, out: 0 };
    return (
      <div style={{ ...s.page, overflow: "hidden" }}>
        <div style={s.detailHeader}>
          <button style={s.backBtn} onClick={() => setSelected(null)}>← All Cameras</button>
          <div style={s.detailTitle}>{selected.name}</div>
          {/* Camera quick-switch pills */}
          <div style={s.camPills}>
            {cameras.map(c => (
              <button
                key={c.id}
                style={{ ...s.pill, ...(c.id === selected.id ? s.pillActive : {}) }}
                onClick={() => setSelected(c)}
              >
                {c.name}
              </button>
            ))}
          </div>
          <div style={{ flex: 1 }} />
          <button style={{ ...s.tabBtn, ...(tab === "heatmap" ? s.tabActive : {}) }} onClick={() => setTab("heatmap")}>Heatmap</button>
        </div>
        <div style={s.detailContent}>
          <StreamPlayer
            name={selected.name}
            style={s.detailVideo}
            objectFit="fill"
            overlay={
              <LineOverlay
                lines={camLines[selected.name] || []}
                camId={selected.name}
                counts={lineCountsFor(selected.name)}
              />
            }
          />
          <div style={s.detailSide}>
            <div style={s.statRow}>
              <StatCard label="IN"  value={camCounts.in}              color="var(--success)" />
              <StatCard label="OUT" value={camCounts.out}             color="var(--danger)"  />
              <StatCard label="Net" value={camCounts.in - camCounts.out} color="var(--accent)"  />
            </div>
            <EventLog logs={camLogs} />
          </div>
        </div>
      </div>
    );
  }

  // ── Camera grid ─────────────────────────────────────────────────────────────
  const cols = cameras.length <= 2 ? cameras.length : 2;
  return (
    <div style={s.page}>
      <TabBar />
      <div style={{ ...s.grid, gridTemplateColumns: `repeat(${cols}, 1fr)` }}>
        {cameras.map(cam => (
          <CameraTile
            key={cam.id}
            camera={cam}
            counts={perCam[cam.name]}
            lines={camLines[cam.name] || []}
            lineCounts={lineCountsFor(cam.name)}
            onClick={() => setSelected(cam)}
          />
        ))}
      </div>
    </div>
  );
}

// ── Styles ────────────────────────────────────────────────────────────────────

const s = {
  page: { display: "flex", flexDirection: "column", height: "100%", padding: 16, gap: 12, overflow: "auto" },

  tabBar:   { display: "flex", alignItems: "center", gap: 4, flexShrink: 0 },
  tabBtn:   { background: "none", border: "1px solid var(--border)", borderRadius: 6, padding: "5px 14px", color: "var(--text-sec)", fontSize: 12, fontWeight: 500, cursor: "pointer" },
  tabActive:{ background: "var(--bg-card)", color: "var(--text-pri)", borderColor: "var(--accent)" },
  totalRow: { marginLeft: "auto", display: "flex", gap: 16, fontSize: 13, fontWeight: 600 },

  grid: { display: "grid", gap: 12, flex: 1, alignContent: "start", gridAutoRows: "min-content" },
  tile: {
    background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: 8,
    overflow: "hidden", cursor: "pointer", transition: "border-color 0.15s",
    display: "flex", flexDirection: "column",
  },
  // 1920/1088 matches the muxer output exactly so the SVG line overlay
  // (normalised coords × container size) aligns with the video content.
  tileVideo: { width: "100%", aspectRatio: "1920/1088", flexShrink: 0 },
  tileBar: {
    display: "flex", alignItems: "center", justifyContent: "space-between",
    padding: "8px 12px", background: "var(--bg-surface)", flexShrink: 0,
  },
  tileName:   { fontSize: 13, fontWeight: 600, color: "var(--text-pri)" },
  tileCounts: { display: "flex", gap: 10 },

  empty:      { flex: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 10 },
  emptyTitle: { fontSize: 16, fontWeight: 600, color: "var(--text-sec)" },
  emptySub:   { fontSize: 13, color: "var(--text-muted)", textAlign: "center" },

  detailHeader: { display: "flex", alignItems: "center", gap: 10, flexShrink: 0, flexWrap: "wrap" },
  backBtn: {
    background: "none", border: "1px solid var(--border)", borderRadius: 6,
    padding: "5px 12px", color: "var(--text-sec)", fontSize: 12, cursor: "pointer", flexShrink: 0,
  },
  detailTitle: { fontSize: 15, fontWeight: 700, color: "var(--text-pri)", flexShrink: 0 },
  camPills: { display: "flex", gap: 4, flexWrap: "wrap" },
  pill: {
    background: "none", border: "1px solid var(--border)", borderRadius: 5,
    padding: "3px 10px", color: "var(--text-muted)", fontSize: 11, cursor: "pointer",
  },
  pillActive: { background: "var(--bg-card)", borderColor: "var(--accent)", color: "var(--text-pri)" },
  detailContent: { display: "flex", gap: 12, flex: 1, minHeight: 0 },
  detailVideo: { flex: "0 0 68%", aspectRatio: "1920/1088", alignSelf: "flex-start", borderRadius: 8, overflow: "hidden", minWidth: 0, maxHeight: "100%" },
  detailSide: { flex: 1, display: "flex", flexDirection: "column", gap: 10, minWidth: 0, overflow: "hidden" },

  statRow:  { display: "flex", gap: 8, flexShrink: 0 },
  stat:     { flex: 1, textAlign: "center", padding: "10px 0" },
  statLabel:{ fontSize: 10, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-muted)", marginBottom: 4 },
  statVal:  { fontSize: 28, fontWeight: 700, fontFamily: "var(--font-mono)" },

  log:      { flex: 1, display: "flex", flexDirection: "column", background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: 8, overflow: "hidden" },
  logHeader:{ display: "flex", justifyContent: "space-between", padding: "8px 12px", borderBottom: "1px solid var(--border)", fontSize: 11, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-sec)", flexShrink: 0 },
  logBody:  { flex: 1, overflowY: "auto", padding: "4px 0", fontFamily: "var(--font-mono)", fontSize: 11 },
  logEmpty: { color: "var(--text-muted)", padding: "16px 12px" },
  logRow:   { display: "flex", alignItems: "center", gap: 8, padding: "2px 12px" },
  logTime:  { color: "var(--text-muted)", minWidth: 68 },
  logBadge: { borderRadius: 3, padding: "1px 5px", fontSize: 9, fontWeight: 700, letterSpacing: "0.06em", minWidth: 24, textAlign: "center" },

  heatPage: { flex: 1, display: "flex", flexDirection: "column", gap: 10, minHeight: 0 },
  heatHeader: { display: "flex", alignItems: "center", gap: 16, flexShrink: 0 },
  heatTitle: { fontSize: 14, fontWeight: 600, color: "var(--text-pri)" },
  heatSub: { fontSize: 12, color: "var(--text-muted)" },
  heatCanvas: {
    flex: 1, background: "var(--bg-surface)", border: "1px solid var(--border)",
    borderRadius: 8, overflow: "hidden", position: "relative", minHeight: 0,
  },
  gridOverlay: {
    position: "absolute", inset: 0,
    backgroundImage: `linear-gradient(var(--border) 1px, transparent 1px), linear-gradient(90deg, var(--border) 1px, transparent 1px)`,
    backgroundSize: `${100 / GRID_COLS}% ${100 / GRID_ROWS}%`,
    opacity: 0.18, pointerEvents: "none",
  },
};
