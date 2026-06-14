import { useEffect, useRef, useState, useCallback } from "react";
import { fetchCameras, fetchCameraLines, fetchHeatmap } from "../api/http";
import LineOverlay from "../components/LineOverlay";
import PageHeader from "../components/PageHeader";
import WeatherBadge from "../components/WeatherBadge";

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

function drawHeatmap(canvas, grid, rows, cols, maxVal) {
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  if (!grid || !rows || !cols) return;
  const cellW = W / cols, cellH = H / rows;
  const norm = maxVal > 0 ? maxVal : 1;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const val = (grid[r]?.[c] ?? 0) / norm;
      if (val < 0.02) continue;
      const [R, G, B] = lerp(val, COLORMAP);
      ctx.globalAlpha = Math.min(0.82, 0.14 + val * 0.66);
      ctx.fillStyle = `rgb(${R},${G},${B})`;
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

function Stat({ label, value }) {
  return (
    <div style={{ textAlign: "center" }}>
      <div style={{ fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em" }}>{label}</div>
      <div style={{ fontSize: 19, fontWeight: 700, fontFamily: "var(--font-mono)", color: "var(--accent)" }}>{value}</div>
    </div>
  );
}

/**
 * Historical crowd-density heatmap. A static, traditional heatmap aggregated
 * from persisted per-minute grids — selectable by camera, time range and
 * weather. Per camera (never a global grid).
 */
export default function SafetyDashboard() {
  const canvasRef = useRef(null);
  const [cameras, setCameras]   = useState([]);
  const [camLines, setCamLines] = useState({});
  const [selCam, setSelCam]     = useState("");
  const [range, setRange]       = useState("24");
  const [start, setStart]       = useState("");
  const [end, setEnd]           = useState("");
  const [weather, setWeather]   = useState("");
  const [stats, setStats]       = useState({ peak: 0, total: 0, samples: 0 });
  const [loading, setLoading]   = useState(false);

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
        drawHeatmap(canvasRef.current, grid, rows, cols, max);
        let total = 0;
        for (const row of grid) for (const v of row) total += v;
        setStats({ peak: Math.round(max), total: Math.round(total), samples });
      })
      .catch(() => {
        drawHeatmap(canvasRef.current, null, 0, 0, 0);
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

        <div style={{ flex: 1 }} />
        <span style={styles.samples}>
          {loading ? "loading…" : `${stats.samples} bucket${stats.samples === 1 ? "" : "s"}`}
        </span>
      </div>

      <div style={styles.canvasWrap}>
        <div style={{ position: "relative", width: "100%", height: "100%", background: "var(--bg-surface)" }}>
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
