import { useEffect, useRef, useState, useCallback } from "react";
import { fetchCameras } from "../api/http";

const GRID_ROWS = 36;
const GRID_COLS = 64;
const DECAY     = 0.92;   // per-frame decay factor

function lerp(t, stops) {
  t = Math.max(0, Math.min(1, t));
  for (let i = 1; i < stops.length; i++) {
    if (t <= stops[i][0]) {
      const prev = stops[i - 1];
      const curr = stops[i];
      const f = (t - prev[0]) / (curr[0] - prev[0]);
      return [
        Math.round(prev[1][0] + f * (curr[1][0] - prev[1][0])),
        Math.round(prev[1][1] + f * (curr[1][1] - prev[1][1])),
        Math.round(prev[1][2] + f * (curr[1][2] - prev[1][2])),
      ];
    }
  }
  return stops[stops.length - 1][1];
}

// Turbo-inspired colormap: black → blue → cyan → green → yellow → red
const COLORMAP = [
  [0.00, [  5,   5,  20]],
  [0.15, [  0,  60, 200]],
  [0.35, [  0, 200, 220]],
  [0.55, [ 50, 220,  50]],
  [0.75, [230, 210,   0]],
  [1.00, [220,  30,  20]],
];

function drawHeatmap(canvas, grid, maxVal) {
  if (!canvas || !grid || !grid.length) return;
  const ctx  = canvas.getContext("2d");
  const W    = canvas.width;
  const H    = canvas.height;
  const cellW = W / GRID_COLS;
  const cellH = H / GRID_ROWS;
  const norm  = maxVal > 0 ? maxVal : 1;

  ctx.clearRect(0, 0, W, H);

  for (let r = 0; r < GRID_ROWS; r++) {
    for (let c = 0; c < GRID_COLS; c++) {
      const val = (grid[r]?.[c] ?? 0) / norm;
      if (val < 0.01) continue;
      const [R, G, B] = lerp(val, COLORMAP);
      ctx.globalAlpha = Math.min(0.9, 0.15 + val * 0.75);
      ctx.fillStyle   = `rgb(${R},${G},${B})`;
      ctx.fillRect(c * cellW, r * cellH, cellW + 0.5, cellH + 0.5);
    }
  }
  ctx.globalAlpha = 1;
}

function Legend() {
  const canvasRef = useRef(null);

  useEffect(() => {
    const c = canvasRef.current;
    if (!c) return;
    const ctx = c.getContext("2d");
    for (let i = 0; i < 200; i++) {
      const [R, G, B] = lerp(i / 199, COLORMAP);
      ctx.fillStyle = `rgb(${R},${G},${B})`;
      ctx.fillRect(i, 0, 1, 16);
    }
  }, []);

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 11, color: "var(--text-muted)" }}>
      <span>Low</span>
      <canvas ref={canvasRef} width={200} height={16} style={{ borderRadius: 3 }} />
      <span>High</span>
    </div>
  );
}

export default function SafetyDashboard({ wsMsg }) {
  const canvasRef  = useRef(null);
  const gridRef    = useRef(null);
  const rafRef     = useRef(null);
  const [stats, setStats]   = useState({ peak: 0, total: 0 });
  const [cameras, setCameras] = useState([]);
  const [selCam,  setSelCam]  = useState("");   // "" = all; heatmap is always global
  const [perCam,  setPerCam]  = useState({});   // { camName: { in, out } } from WS

  useEffect(() => {
    fetchCameras().then(r => setCameras(r.data)).catch(() => {});
  }, []);

  // Initialise flat Float32 grid
  useEffect(() => {
    gridRef.current = Array.from({ length: GRID_ROWS }, () => new Float32Array(GRID_COLS));
  }, []);

  // Track per-camera crossing counts from WS
  useEffect(() => {
    if (!wsMsg || wsMsg.type !== "crossing") return;
    const d = wsMsg.data;
    setPerCam(prev => {
      const cur = prev[d.stream_id] || { in: 0, out: 0 };
      return { ...prev, [d.stream_id]: { in: cur.in + (d.direction === "in" ? 1 : 0), out: cur.out + (d.direction === "out" ? 1 : 0) } };
    });
  }, [wsMsg]);

  // Ingest heatmap WS messages
  useEffect(() => {
    if (!wsMsg || wsMsg.type !== "heatmap") return;
    const incoming = wsMsg.data;
    if (!Array.isArray(incoming) || !Array.isArray(incoming[0])) return;
    const grid = gridRef.current;
    if (!grid) return;

    for (let r = 0; r < Math.min(GRID_ROWS, incoming.length); r++) {
      for (let c = 0; c < Math.min(GRID_COLS, incoming[r].length); c++) {
        grid[r][c] = Math.max(grid[r][c], incoming[r][c] ?? 0);
      }
    }
  }, [wsMsg]);

  // Render loop with decay
  useEffect(() => {
    let frame = 0;
    const loop = () => {
      const grid = gridRef.current;
      if (grid) {
        let peak  = 0;
        let total = 0;
        for (let r = 0; r < GRID_ROWS; r++) {
          for (let c = 0; c < GRID_COLS; c++) {
            grid[r][c] *= DECAY;
            if (grid[r][c] < 0.5) grid[r][c] = 0;
            if (grid[r][c] > peak) peak = grid[r][c];
            total += grid[r][c];
          }
        }
        // render every other frame to save GPU
        if (frame % 2 === 0) {
          drawHeatmap(canvasRef.current, grid, peak);
          setStats({ peak: Math.round(peak), total: Math.round(total) });
        }
      }
      frame++;
      rafRef.current = requestAnimationFrame(loop);
    };
    rafRef.current = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(rafRef.current);
  }, []);

  // Resize canvas to container
  const containerRef = useRef(null);
  useEffect(() => {
    const resize = () => {
      const el = containerRef.current;
      const c  = canvasRef.current;
      if (!el || !c) return;
      c.width  = el.clientWidth;
      c.height = el.clientHeight;
    };
    resize();
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);

  const displayCams = selCam ? cameras.filter(c => c.name === selCam) : cameras;

  return (
    <div style={styles.page}>
      {/* Camera selector */}
      <div style={styles.camBar}>
        <span style={styles.camLabel}>Camera</span>
        {[{ id: "", name: "All" }, ...cameras].map(c => (
          <button
            key={c.id}
            style={{ ...styles.pill, ...(( selCam || "All") === c.name ? styles.pillActive : {}) }}
            onClick={() => setSelCam(c.name === "All" ? "" : c.name)}
          >
            {c.name}
          </button>
        ))}
        {/* Per-camera live crossing stats */}
        {displayCams.length > 0 && (
          <div style={styles.camStats}>
            {displayCams.map(c => {
              const n = perCam[c.name] || { in: 0, out: 0 };
              return (
                <span key={c.name} style={styles.camStat}>
                  <strong style={{ color: "var(--text-pri)" }}>{c.name}</strong>
                  <span style={{ color: "var(--success)" }}>↑{n.in}</span>
                  <span style={{ color: "var(--danger)" }}>↓{n.out}</span>
                </span>
              );
            })}
          </div>
        )}
      </div>

      <div style={styles.header}>
        <div>
          <h1 style={styles.title}>Crowd Density Heatmap</h1>
          <p style={styles.sub}>Real-time thermal gradient — {GRID_ROWS}×{GRID_COLS} grid · decay {DECAY} · aggregated across all cameras</p>
        </div>
        <div style={styles.statRow}>
          <Stat label="Peak cell" value={stats.peak} />
          <Stat label="Σ density" value={stats.total.toLocaleString()} />
          <Legend />
        </div>
      </div>

      <div ref={containerRef} style={styles.canvasWrap}>
        <canvas ref={canvasRef} style={{ display: "block", width: "100%", height: "100%" }} />
        <div style={styles.gridOverlay} aria-hidden="true" />
      </div>
    </div>
  );
}

function Stat({ label, value }) {
  return (
    <div style={{ textAlign: "center" }}>
      <div style={{ fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em" }}>{label}</div>
      <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "var(--font-mono)", color: "var(--accent)" }}>{value}</div>
    </div>
  );
}

const styles = {
  page: {
    display: "flex",
    flexDirection: "column",
    height: "100%",
    padding: 16,
    gap: 12,
  },
  camBar:    { display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", flexShrink: 0 },
  camLabel:  { fontSize: 11, fontWeight: 600, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em", marginRight: 4 },
  pill:      { background: "none", border: "1px solid var(--border)", borderRadius: 5, padding: "4px 12px", color: "var(--text-sec)", fontSize: 12, cursor: "pointer" },
  pillActive:{ background: "var(--bg-card)", borderColor: "var(--accent)", color: "var(--text-pri)", fontWeight: 600 },
  camStats:  { display: "flex", gap: 14, marginLeft: 8 },
  camStat:   { display: "flex", gap: 6, alignItems: "center", fontSize: 12 },
  header: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "flex-end",
    flexShrink: 0,
  },
  title: { fontSize: 18, fontWeight: 700, color: "var(--text-pri)" },
  sub:   { fontSize: 12, color: "var(--text-muted)", marginTop: 2 },
  statRow: { display: "flex", alignItems: "center", gap: 24 },
  canvasWrap: {
    flex: 1,
    background: "var(--bg-surface)",
    border: "1px solid var(--border)",
    borderRadius: 8,
    overflow: "hidden",
    position: "relative",
  },
  gridOverlay: {
    position: "absolute",
    inset: 0,
    backgroundImage: `
      linear-gradient(var(--border) 1px, transparent 1px),
      linear-gradient(90deg, var(--border) 1px, transparent 1px)
    `,
    backgroundSize: `${100 / GRID_COLS}% ${100 / GRID_ROWS}%`,
    opacity: 0.18,
    pointerEvents: "none",
  },
};
