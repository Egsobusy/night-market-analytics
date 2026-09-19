import { useEffect, useRef, useState, useCallback } from "react";
import { fetchCameras, fetchCameraLines, fetchHeatmap } from "../api/http";
import LineOverlay from "../components/LineOverlay";
import PageHeader from "../components/PageHeader";
import WeatherBadge from "../components/WeatherBadge";
import StreamPlayer from "../components/StreamPlayer";

function lerp(t, stops) {
  t = Math.max(0, Math.min(1, t));
  for (let i = 1; i < stops.length; i++) {
    if (t <= stops[i][0]) {
      const prev = stops[i - 1], curr = stops[i];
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

const TIME_PRESETS = [
  { value: "1",   label: "Last hour" },
  { value: "6",   label: "Last 6h" },
  { value: "24",  label: "Last 24h" },
  { value: "168", label: "Last 7d" },
  { value: "custom", label: "Custom" },
];

const WEATHERS = ["", "Clear", "Cloudy", "Rain", "Storm"];

// Normalisation ceiling: the 90th-percentile non-zero cell. Crowd density is
// very peaked (a few hot cells dwarf the rest); keying off ~p90 instead of the
// max lets the mid/low field reach warm, visible colours instead of dim blue.
const NORM_PCT = 0.90;
function normCeiling(grid) {
  const vals = [];
  for (const row of grid) for (const v of row) if (v > 0) vals.push(v);
  if (!vals.length) return 0;
  vals.sort((a, b) => a - b);
  return vals[Math.min(vals.length - 1, Math.floor(vals.length * NORM_PCT))] || vals[vals.length - 1];
}

// Draw a smooth heat field: paint the coarse grid into an offscreen
// cell-resolution canvas, then upscale with bilinear smoothing so densities
// read as soft blobs. Gamma < 1 lifts mid/low density so it's actually visible.
const GAMMA = 0.5;

// maxAlpha caps peak-cell opacity — lower over the live camera feed so the
// scene stays visible underneath.
function drawHeatmap(canvas, grid, rows, cols, maxAlpha = 0.95) {
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  if (!grid || !rows || !cols) return;
  const norm = normCeiling(grid);
  if (norm <= 0) return;

  const off = document.createElement("canvas");
  off.width = cols; off.height = rows;
  const octx = off.getContext("2d");
  const img = octx.createImageData(cols, rows);
  const alphaScale = maxAlpha / 0.95;   // same 0.4→0.95 curve, uniformly scaled
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const raw = grid[r]?.[c] ?? 0;
      const i = (r * cols + c) * 4;
      if (raw <= 0) { img.data[i + 3] = 0; continue; }
      const t = Math.min(1, raw / norm);
      const intensity = Math.pow(t, GAMMA);          // lift lows
      const [R, G, B] = lerp(intensity, COLORMAP);
      img.data[i] = R; img.data[i + 1] = G; img.data[i + 2] = B;
      img.data[i + 3] = Math.round(Math.min(maxAlpha, (0.4 + 0.55 * intensity) * alphaScale) * 255);
    }
  }
  octx.putImageData(img, 0, 0);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(off, 0, 0, cols, rows, 0, 0, W, H);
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

function Stat({ label, value }) {
  return (
    <div style={{ textAlign: "center" }}>
      <div style={{ fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em" }}>{label}</div>
      <div style={{ fontSize: 19, fontWeight: 700, fontFamily: "var(--font-mono)", color: "var(--accent)" }}>{value}</div>
    </div>
  );
}

// Historical per-camera density heatmap, aggregated from persisted per-minute grids.
const OVERLAY_MAX_ALPHA = 0.8;   // cap when drawn over the live camera feed

export default function SafetyDashboard() {
  const canvasRef = useRef(null);
  const gridRef   = useRef({ grid: null, rows: 0, cols: 0 });   // last-fetched grid, for redraw on opacity/camera toggle
  const [cameras, setCameras]   = useState([]);
  const [camLines, setCamLines] = useState({});
  const [selCam, setSelCam]     = useState("");
  const [range, setRange]       = useState("24");
  const [start, setStart]       = useState("");
  const [end, setEnd]           = useState("");
  const [weather, setWeather]   = useState("");
  const [stats, setStats]       = useState({ peak: 0, total: 0, samples: 0 });
  const [loading, setLoading]   = useState(false);
  const [showCamera, setShowCamera] = useState(true);   // overlay heatmap on the live feed vs. a plain background
  const [heatOpacity, setHeatOpacity] = useState(1);     // 0.4–1 slider, scales OVERLAY_MAX_ALPHA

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

  // Repaint the last-fetched grid — kept in a ref so changing the camera-overlay
  // toggle or opacity slider redraws in place instead of refetching from the API.
  const redrawRef = useRef(() => {});
  useEffect(() => {
    redrawRef.current = () => {
      const { grid, rows, cols } = gridRef.current;
      const maxAlpha = (showCamera ? OVERLAY_MAX_ALPHA : 0.95) * heatOpacity;
      drawHeatmap(canvasRef.current, grid, rows, cols, maxAlpha);
    };
    redrawRef.current();
  }, [showCamera, heatOpacity]);

  const load = useCallback(() => {
    if (!selCam) return;
    const params = { stream_id: selCam };
    if (weather) params.weather = weather;
    if (range === "custom") {
      if (start) params.start = new Date(start).toISOString();
      if (end)   params.end   = new Date(end).toISOString();
      if (!start && !end) params.hours = 24;
    } else {
      params.hours = Number(range);
    }
    setLoading(true);
    fetchHeatmap(params)
      .then(r => {
        const { rows, cols, grid, max, samples } = r.data;
        gridRef.current = { grid, rows, cols };
        redrawRef.current();
        let total = 0;
        for (const row of grid) for (const v of row) total += v;
        setStats({ peak: Math.round(max), total: Math.round(total), samples });
      })
      .catch(() => {
        gridRef.current = { grid: null, rows: 0, cols: 0 };
        redrawRef.current();
        setStats({ peak: 0, total: 0, samples: 0 });
      })
      .finally(() => setLoading(false));
  }, [selCam, range, start, end, weather]);

  // Auto-reload on camera/range/weather change (custom range waits for Apply).
  useEffect(() => {
    if (range === "custom") return;
    load();
  }, [selCam, range, weather, load]);

  return (
    <div style={styles.page}>
      <PageHeader
        title="Crowd Density Heatmap"
        subtitle="Where people concentrated, aggregated over a time range — filterable by weather. Historical (not live)."
        actions={
          <div style={styles.statRow}>
            <WeatherBadge />
            <Stat label="Peak cell" value={stats.peak} />
            <Stat label="Σ density" value={stats.total.toLocaleString()} />
            <Legend />
          </div>
        }
      />

      <div style={styles.toolbar}>
        <span style={styles.lbl}>Camera</span>
        {cameras.map(c => (
          <button
            key={c.id}
            style={{ ...styles.pill, ...(selCam === c.name ? styles.pillActive : {}) }}
            onClick={() => setSelCam(c.name)}
          >
            {c.name}
          </button>
        ))}

        <span style={{ ...styles.lbl, marginLeft: 12 }}>Range</span>
        <select style={styles.select} value={range} onChange={e => setRange(e.target.value)}>
          {TIME_PRESETS.map(p => <option key={p.value} value={p.value}>{p.label}</option>)}
        </select>

        {range === "custom" && (
          <>
            <input type="datetime-local" style={styles.select} value={start} onChange={e => setStart(e.target.value)} />
            <input type="datetime-local" style={styles.select} value={end} onChange={e => setEnd(e.target.value)} />
            <button style={styles.pill} onClick={load}>Apply</button>
          </>
        )}

        <span style={{ ...styles.lbl, marginLeft: 12 }}>Weather</span>
        <select style={styles.select} value={weather} onChange={e => setWeather(e.target.value)}>
          {WEATHERS.map(w => <option key={w || "all"} value={w}>{w || "All"}</option>)}
        </select>

        <button
          style={{ ...styles.pill, marginLeft: 12, ...(showCamera ? styles.pillActive : {}) }}
          onClick={() => setShowCamera(v => !v)}
          title="Overlay the heatmap on the live camera feed instead of a plain background"
        >
          🎥 {showCamera ? "Camera on" : "Camera off"}
        </button>
        {showCamera && (
          <>
            <span style={{ ...styles.lbl, marginLeft: 8 }}>Heat</span>
            <input
              type="range" min="0.4" max="1" step="0.05"
              value={heatOpacity}
              onChange={e => setHeatOpacity(Number(e.target.value))}
              style={styles.slider}
              title="Heatmap opacity — lower to see more of the camera through it"
            />
          </>
        )}

        <div style={{ flex: 1 }} />
        <span style={styles.samples}>
          {loading ? "loading…" : `${stats.samples} bucket${stats.samples === 1 ? "" : "s"}`}
        </span>
      </div>

      <div style={styles.canvasWrap}>
        <div style={{ position: "relative", width: "100%", height: "100%", background: "var(--bg-surface)" }}>
          {showCamera && selCam && (
            <StreamPlayer
              key={selCam}
              name={selCam}
              sourceType={cameras.find(c => c.name === selCam)?.type}
              style={{ position: "absolute", inset: 0, width: "100%", height: "100%", zIndex: 0 }}
              objectFit="fill"
            />
          )}
          <canvas
            ref={canvasRef}
            width={1280}
            height={720}
            style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none", zIndex: 1 }}
          />
          <LineOverlay lines={camLines[selCam] || []} camId={`heat-${selCam}`} />
          {stats.samples === 0 && !loading && (
            <div style={styles.empty}>No heatmap data for this camera / range / weather.</div>
          )}
        </div>
      </div>
    </div>
  );
}

const styles = {
  page: { display: "flex", flexDirection: "column", height: "100%", padding: "16px 20px" },
  statRow: { display: "flex", alignItems: "center", gap: 22, flexWrap: "wrap" },
  toolbar: { display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginBottom: 12, flexShrink: 0 },
  lbl: { fontSize: 11, fontWeight: 600, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em", marginRight: 4 },
  pill: {
    background: "none", border: "1px solid var(--border)", borderRadius: 6,
    padding: "4px 12px", color: "var(--text-sec)", fontSize: 12, cursor: "pointer",
  },
  pillActive: { background: "var(--accent-soft)", border: "1px solid var(--accent)", color: "var(--text-pri)", fontWeight: 600 },
  select: { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "5px 8px", color: "var(--text-pri)", fontSize: 12 },
  slider: { width: 90, accentColor: "var(--accent)" },
  samples: { fontSize: 11, color: "var(--text-muted)" },
  canvasWrap: {
    flex: 1, minHeight: 0, aspectRatio: "1920/1088", maxWidth: "100%", margin: "0 auto", width: "100%",
    border: "1px solid var(--border)", borderRadius: "var(--radius)",
    overflow: "hidden", position: "relative", boxShadow: "var(--shadow-card)",
  },
  empty: {
    position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center",
    color: "var(--text-muted)", fontSize: 13, zIndex: 2, pointerEvents: "none",
  },
};
