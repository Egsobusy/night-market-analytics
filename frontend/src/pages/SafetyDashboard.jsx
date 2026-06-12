import { useEffect, useRef, useState } from "react";
import { fetchCameras, fetchCameraLines } from "../api/http";
import StreamPlayer from "../components/StreamPlayer";
import LineOverlay from "../components/LineOverlay";
import PageHeader from "../components/PageHeader";

const GRID_ROWS = 36;
const GRID_COLS = 64;
const DECAY     = 0.92;   // per-render-frame decay factor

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

// Turbo-inspired colormap: blue → cyan → green → yellow → red
const COLORMAP = [
  [0.00, [  0,  40, 140]],
  [0.25, [  0, 140, 220]],
  [0.50, [ 50, 210,  90]],
  [0.75, [235, 205,   0]],
  [1.00, [235,  60,  40]],
];

function drawHeatmap(canvas, grid, maxVal) {
  if (!canvas || !grid || !grid.length) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  const cellW = W / GRID_COLS, cellH = H / GRID_ROWS;
  const norm = maxVal > 0 ? maxVal : 1;
  ctx.clearRect(0, 0, W, H);
  for (let r = 0; r < GRID_ROWS; r++) {
    for (let c = 0; c < GRID_COLS; c++) {
      const val = (grid[r]?.[c] ?? 0) / norm;
      if (val < 0.02) continue;
      const [R, G, B] = lerp(val, COLORMAP);
      ctx.globalAlpha = Math.min(0.78, 0.12 + val * 0.66);
      ctx.fillStyle = `rgb(${R},${G},${B})`;
      // Slight bleed so adjacent cells blend instead of showing a hard grid
      ctx.fillRect(c * cellW - 0.5, r * cellH - 0.5, cellW + 1, cellH + 1);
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
      ctx.fillRect(i, 0, 1, 14);
    }
  }, []);
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 11, color: "var(--text-muted)" }}>
      <span>Low</span>
      <canvas ref={canvasRef} width={200} height={14} style={{ borderRadius: 3 }} />
      <span>High</span>
    </div>
  );
}

function Stat({ label, value, color }) {
  return (
    <div style={{ textAlign: "center" }}>
      <div style={{ fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em" }}>{label}</div>
      <div style={{ fontSize: 19, fontWeight: 700, fontFamily: "var(--font-mono)", color: color || "var(--accent)" }}>{value}</div>
    </div>
  );
}

/**
 * Per-camera crowd-density heatmap rendered ON TOP of that camera's live
 * video. Each camera has its own grid on the edge; this page subscribes to
 * the selected camera's stream of windowed grids and applies decay.
 */
export default function SafetyDashboard({ wsMsg }) {
  const canvasRef = useRef(null);
  const gridRef   = useRef(null);
  const rafRef    = useRef(null);
  const selRef    = useRef("");
  const [cameras, setCameras]   = useState([]);
  const [camLines, setCamLines] = useState({});
  const [selCam, setSelCam]     = useState("");
  const [stats, setStats]       = useState({ peak: 0, total: 0 });
  const [showVideo, setShowVideo] = useState(true);

  useEffect(() => {
    fetchCameras().then(r => {
      setCameras(r.data);
      if (r.data.length > 0) setSelCam(prev => prev || r.data[0].name);
      r.data.forEach(cam => {
        fetchCameraLines(cam.id)
          .then(lr => setCamLines(prev => ({ ...prev, [cam.name]: lr.data })))
          .catch(() => {});
      });
    }).catch(() => {});
  }, []);

  // Reset the grid when switching cameras
  useEffect(() => {
    selRef.current = selCam;
    gridRef.current = Array.from({ length: GRID_ROWS }, () => new Float32Array(GRID_COLS));
  }, [selCam]);

  // Ingest heatmap WS messages for the selected camera only
  useEffect(() => {
    if (!wsMsg || wsMsg.type !== "heatmap") return;
    const d = wsMsg.data;
    if (!d || d.stream_id !== selRef.current) return;
    const incoming = d.grid;
    if (!Array.isArray(incoming) || !Array.isArray(incoming[0])) return;
    const grid = gridRef.current;
    if (!grid) return;
    for (let r = 0; r < Math.min(GRID_ROWS, incoming.length); r++)
      for (let c = 0; c < Math.min(GRID_COLS, incoming[r].length); c++)
        grid[r][c] = Math.max(grid[r][c], incoming[r][c] ?? 0);
  }, [wsMsg]);

  // Render loop with decay
  useEffect(() => {
    let frame = 0;
    const loop = () => {
      const grid = gridRef.current;
      if (grid) {
        let peak = 0, total = 0;
        for (let r = 0; r < GRID_ROWS; r++)
          for (let c = 0; c < GRID_COLS; c++) {
            grid[r][c] *= DECAY;
            if (grid[r][c] < 0.4) grid[r][c] = 0;
            if (grid[r][c] > peak) peak = grid[r][c];
            total += grid[r][c];
          }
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

  const heatmapOverlay = (
    <>
      <canvas
        ref={canvasRef}
        width={1280}
        height={720}
        style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none", zIndex: 1 }}
      />
      <LineOverlay lines={camLines[selCam] || []} camId={`heat-${selCam}`} />
    </>
  );

  return (
    <div style={styles.page}>
      <PageHeader
        title="Crowd Density Heatmap"
        subtitle={`Where people concentrate in each camera's view — ${GRID_ROWS}×${GRID_COLS} grid, refreshed every second, fading with time.`}
        actions={
          <div style={styles.statRow}>
            <Stat label="Peak cell" value={stats.peak} />
            <Stat label="Σ density" value={stats.total.toLocaleString()} />
            <Legend />
          </div>
        }
      />

      <div style={styles.toolbar}>
        <span style={styles.camLabel}>Camera</span>
        {cameras.map(c => (
          <button
            key={c.id}
            style={{ ...styles.pill, ...(selCam === c.name ? styles.pillActive : {}) }}
            onClick={() => setSelCam(c.name)}
          >
            {c.name}
          </button>
        ))}
        <div style={{ flex: 1 }} />
        <button style={{ ...styles.pill, ...(showVideo ? {} : styles.pillActive) }} onClick={() => setShowVideo(v => !v)}>
          {showVideo ? "Hide video" : "Show video"}
        </button>
      </div>

      <div style={styles.canvasWrap}>
        {selCam && showVideo ? (
          <StreamPlayer
            key={selCam}
            name={selCam}
            style={{ width: "100%", height: "100%" }}
            objectFit="fill"
            overlay={heatmapOverlay}
          />
        ) : (
          <div style={{ position: "relative", width: "100%", height: "100%", background: "var(--bg-surface)" }}>
            {heatmapOverlay}
          </div>
        )}
      </div>
    </div>
  );
}

const styles = {
  page: { display: "flex", flexDirection: "column", height: "100%", padding: "16px 20px" },
  statRow: { display: "flex", alignItems: "center", gap: 22 },
  toolbar: { display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginBottom: 12, flexShrink: 0 },
  camLabel: { fontSize: 11, fontWeight: 600, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em", marginRight: 4 },
  pill: {
    background: "none", border: "1px solid var(--border)", borderRadius: 6,
    padding: "4px 12px", color: "var(--text-sec)", fontSize: 12, cursor: "pointer",
    transition: "border-color 0.12s, color 0.12s",
  },
  pillActive: { background: "var(--accent-soft)", border: "1px solid var(--accent)", color: "var(--text-pri)", fontWeight: 600 },
  canvasWrap: {
    flex: 1, minHeight: 0, aspectRatio: "1920/1088", maxWidth: "100%", margin: "0 auto",
    width: "100%",
    border: "1px solid var(--border)", borderRadius: "var(--radius)",
    overflow: "hidden", position: "relative", boxShadow: "var(--shadow-card)",
  },
};
