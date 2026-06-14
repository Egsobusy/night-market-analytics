import { useEffect, useState, useCallback } from "react";
import {
  PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer,
  BarChart, Bar, XAxis, YAxis, CartesianGrid,
  LineChart, Line,
  ScatterChart, Scatter, ZAxis,
} from "recharts";
import {
  fetchCameras,
  fetchDemographics,
  fetchHourlyTraffic,
  fetchTimeline,
  fetchDwell,
  fetchPeaks,
} from "../api/http";
import WeatherBadge from "../components/WeatherBadge";

const WEATHERS = ["", "Clear", "Cloudy", "Rain", "Storm"];

const COLORS = ["#4f8ef7", "#38a169", "#d69e2e", "#e53e3e", "#805ad5", "#dd6b20"];
const DARK_TT = {
  contentStyle: { background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 },
  labelStyle:   { color: "var(--text-sec)" },
  itemStyle:    { color: "var(--text-pri)" },
};
const AXIS_TICK = { fill: "#718096", fontSize: 11 };

function SectionTitle({ children }) {
  return (
    <h2 style={{ fontSize: 12, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-sec)", marginBottom: 12 }}>
      {children}
    </h2>
  );
}

function ChartCard({ title, children, style }) {
  return (
    <div className="card" style={{ display: "flex", flexDirection: "column", ...style }}>
      <SectionTitle>{title}</SectionTitle>
      <div style={{ flex: 1, minHeight: 0 }}>{children}</div>
    </div>
  );
}

function EmptyChart({ label }) {
  return (
    <div style={{ height: 200, display: "flex", alignItems: "center", justifyContent: "center", color: "var(--text-muted)", fontSize: 12, textAlign: "center" }}>
      {label}
    </div>
  );
}

function GenderPie({ data }) {
  const entries = Object.entries(data).map(([name, value]) => ({ name, value }));
  if (entries.length === 0)
    return <EmptyChart label="No demographic data yet — requires the age/gender classifier (SGIE)" />;
  return (
    <ResponsiveContainer width="100%" height={200}>
      <PieChart>
        <Pie data={entries} dataKey="value" nameKey="name" cx="50%" cy="50%" innerRadius={50} outerRadius={80} paddingAngle={3}>
          {entries.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
        </Pie>
        <Tooltip {...DARK_TT} />
        <Legend wrapperStyle={{ fontSize: 12, color: "var(--text-sec)" }} />
      </PieChart>
    </ResponsiveContainer>
  );
}

function AgePie({ data }) {
  const entries = Object.entries(data).map(([name, value]) => ({ name, value }));
  if (entries.length === 0)
    return <EmptyChart label="No demographic data yet — requires the age/gender classifier (SGIE)" />;
  return (
    <ResponsiveContainer width="100%" height={200}>
      <PieChart>
        <Pie data={entries} dataKey="value" nameKey="name" cx="50%" cy="50%" outerRadius={80} paddingAngle={2}>
          {entries.map((_, i) => <Cell key={i} fill={COLORS[(i + 2) % COLORS.length]} />)}
        </Pie>
        <Tooltip {...DARK_TT} />
        <Legend wrapperStyle={{ fontSize: 12, color: "var(--text-sec)" }} />
      </PieChart>
    </ResponsiveContainer>
  );
}

function HourlyBar({ data }) {
  const formatted = data.map((d) => ({
    ...d,
    hour: new Date(d.hour).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false }),
  }));
  return (
    <ResponsiveContainer width="100%" height={220}>
      <BarChart data={formatted} margin={{ top: 4, right: 8, left: -8, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="hour" tick={AXIS_TICK} interval="preserveStartEnd" />
        <YAxis tick={AXIS_TICK} />
        <Tooltip {...DARK_TT} />
        <Legend wrapperStyle={{ fontSize: 12, color: "var(--text-sec)" }} />
        <Bar dataKey="entries" stackId="a" fill="#4f8ef7" name="Entries" />
        <Bar dataKey="exits"   stackId="a" fill="#e53e3e" name="Exits"   />
      </BarChart>
    </ResponsiveContainer>
  );
}

function TimelineLine({ data }) {
  const formatted = data.map((d) => ({
    ...d,
    ts: new Date(d.ts).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false }),
  }));
  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={formatted} margin={{ top: 4, right: 24, left: -8, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="ts" tick={AXIS_TICK} interval="preserveStartEnd" />
        <YAxis yAxisId="left"  tick={AXIS_TICK} />
        <YAxis yAxisId="right" orientation="right" tick={AXIS_TICK} />
        <Tooltip {...DARK_TT} />
        <Legend wrapperStyle={{ fontSize: 12, color: "var(--text-sec)" }} />
        <Line yAxisId="left"  type="monotone" dataKey="in"  stroke="#38a169" dot={false} name="IN"  strokeWidth={2} />
        <Line yAxisId="right" type="monotone" dataKey="out" stroke="#e53e3e" dot={false} name="OUT" strokeWidth={2} />
      </LineChart>
    </ResponsiveContainer>
  );
}

function DwellScatter({ data }) {
  const AGE_GROUPS = [...new Set(data.map((d) => d.age_group || "unknown"))];
  const byAge = AGE_GROUPS.map((ag) => ({
    name: ag,
    points: data
      .filter((d) => (d.age_group || "unknown") === ag)
      .map((d) => ({ x: d.track_id % 200, y: Math.round(d.dwell_secs), z: 1 })),
  }));
  return (
    <ResponsiveContainer width="100%" height={220}>
      <ScatterChart margin={{ top: 4, right: 8, left: -8, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="x" name="track" type="number" tick={AXIS_TICK} />
        <YAxis dataKey="y" name="dwell (s)" type="number" tick={AXIS_TICK} />
        <ZAxis range={[20, 20]} />
        <Tooltip {...DARK_TT} cursor={{ strokeDasharray: "3 3" }} />
        <Legend wrapperStyle={{ fontSize: 12, color: "var(--text-sec)" }} />
        {byAge.map((group, i) => (
          <Scatter key={group.name} name={group.name} data={group.points} fill={COLORS[i % COLORS.length]} opacity={0.75} />
        ))}
      </ScatterChart>
    </ResponsiveContainer>
  );
}

function PeakHoursBar({ data }) {
  // Fill all 24 hour slots so quiet hours are visible as gaps
  const byHour = Object.fromEntries(data.map((d) => [d.hour, d.crowd]));
  const formatted = Array.from({ length: 24 }, (_, h) => ({
    hour: `${String(h).padStart(2, "0")}:00`,
    crowd: byHour[h] || 0,
  }));
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={formatted} margin={{ top: 4, right: 8, left: -8, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="hour" tick={AXIS_TICK} interval={2} />
        <YAxis tick={AXIS_TICK} />
        <Tooltip {...DARK_TT} />
        <Bar dataKey="crowd" name="Unique people" fill="#4f8ef7" radius={[2, 2, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

// ── Camera selector pills ─────────────────────────────────────────────────────

function CameraSelector({ cameras, selected, onChange }) {
  return (
    <div style={cs.bar}>
      <span style={cs.label}>Camera</span>
      {[{ id: "", name: "All" }, ...cameras].map(c => (
        <button
          key={c.id}
          style={{ ...cs.pill, ...(selected === c.name ? cs.pillActive : {}) }}
          onClick={() => onChange(c.name === "All" ? "" : c.name)}
        >
          {c.name}
        </button>
      ))}
    </div>
  );
}

const cs = {
  bar:       { display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", flexShrink: 0 },
  label:     { fontSize: 11, fontWeight: 600, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em", marginRight: 4 },
  pill:      { background: "none", border: "1px solid var(--border)", borderRadius: 5, padding: "4px 12px", color: "var(--text-sec)", fontSize: 12, cursor: "pointer" },
  pillActive:{ background: "var(--accent-soft)", border: "1px solid var(--accent)", color: "var(--text-pri)", fontWeight: 600 },
  select:    { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 5, padding: "5px 8px", color: "var(--text-pri)", fontSize: 12 },
};

// ── Main page ─────────────────────────────────────────────────────────────────

export default function BIDashboard() {
  const [cameras, setCameras]   = useState([]);
  const [selCam,  setSelCam]    = useState("");   // "" = all cameras
  const [weather, setWeather]   = useState("");   // "" = all weather
  const [demo,    setDemo]      = useState({ gender: {}, age_groups: {} });
  const [hourly,  setHourly]    = useState([]);
  const [timeline, setTimeline] = useState([]);
  const [dwell,   setDwell]     = useState([]);
  const [peaks,   setPeaks]     = useState([]);
  const [loading, setLoading]   = useState(true);

  useEffect(() => {
    fetchCameras().then(r => setCameras(r.data)).catch(() => {});
  }, []);

  const loadData = useCallback((streamId, weatherType) => {
    setLoading(true);
    const p = {
      ...(streamId ? { stream_id: streamId } : {}),
      ...(weatherType ? { weather: weatherType } : {}),
    };
    Promise.all([
      fetchDemographics({ hours: 24, ...p }),
      fetchHourlyTraffic({ hours: 24, ...p }),
      fetchTimeline({ minutes: 60, ...p }),
      fetchDwell({ hours: 24, limit: 300, ...p }),
      fetchPeaks(p),
    ]).then(([d, h, t, dw, pk]) => {
      setDemo(d.data);
      setHourly(h.data);
      setTimeline(t.data);
      setDwell(dw.data);
      setPeaks(pk.data);
    }).catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => { loadData(selCam, weather); }, [selCam, weather, loadData]);

  return (
    <div style={styles.page}>
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <CameraSelector cameras={cameras} selected={selCam || "All"} onChange={setSelCam} />
        <span style={cs.label}>Weather</span>
        <select style={cs.select} value={weather} onChange={e => setWeather(e.target.value)}>
          {WEATHERS.map(w => <option key={w || "all"} value={w}>{w || "All"}</option>)}
        </select>
        <div style={{ flex: 1 }} />
        <WeatherBadge />
      </div>

      {loading && <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "4px 0" }}>Loading…</div>}

      <div style={styles.grid}>
        <ChartCard title="Gender Distribution" style={{ gridArea: "gender" }}>
          <GenderPie data={demo.gender} />
        </ChartCard>
        <ChartCard title="Age Groups" style={{ gridArea: "age" }}>
          <AgePie data={demo.age_groups} />
        </ChartCard>
        <ChartCard title="Hourly Traffic — Entries vs Exits (24 h)" style={{ gridArea: "hourly" }}>
          <HourlyBar data={hourly} />
        </ChartCard>
        <ChartCard title="Per-Minute IN / OUT (last 60 min)" style={{ gridArea: "timeline" }}>
          <TimelineLine data={timeline} />
        </ChartCard>
        <ChartCard title="Dwell Time Scatter by Age Group" style={{ gridArea: "dwell" }}>
          <DwellScatter data={dwell} />
        </ChartCard>
        <ChartCard title="Peak Hours — unique people per hour (last 7 days)" style={{ gridArea: "radar" }}>
          <PeakHoursBar data={peaks} />
        </ChartCard>
      </div>
    </div>
  );
}

const styles = {
  page: {
    display: "flex",
    flexDirection: "column",
    gap: 12,
    padding: 16,
    height: "calc(100vh - 52px)",
    overflowY: "auto",
  },
  grid: {
    display: "grid",
    gridTemplateAreas: `
      "gender  age"
      "hourly  hourly"
      "timeline timeline"
      "dwell   radar"
    `,
    gridTemplateColumns: "1fr 1fr",
    gap: 12,
  },
};
