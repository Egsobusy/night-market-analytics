import { useEffect, useState } from "react";
import {
  PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer,
  BarChart, Bar, XAxis, YAxis, CartesianGrid,
  LineChart, Line,
  ScatterChart, Scatter, ZAxis,
  RadarChart, Radar, PolarGrid, PolarAngleAxis, PolarRadiusAxis,
} from "recharts";
import {
  fetchDemographics,
  fetchHourlyTraffic,
  fetchTimeline,
  fetchDwell,
  fetchPeaks,
} from "../api/http";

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

// ── Gender pie ────────────────────────────────────────────────────────────────
function GenderPie({ data }) {
  const entries = Object.entries(data).map(([name, value]) => ({ name, value }));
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

// ── Age group pie ─────────────────────────────────────────────────────────────
function AgePie({ data }) {
  const entries = Object.entries(data).map(([name, value]) => ({ name, value }));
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

// ── Stacked bar (hourly entries vs exits) ─────────────────────────────────────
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

// ── Dual-axis line (timeline) ─────────────────────────────────────────────────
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

// ── Dwell scatter ─────────────────────────────────────────────────────────────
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
        <XAxis dataKey="x" name="track" type="number" tick={AXIS_TICK} label={{ value: "track mod 200", fill: "#718096", fontSize: 10, position: "insideBottom", offset: -2 }} />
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

// ── Peak radar ────────────────────────────────────────────────────────────────
function PeakRadar({ data }) {
  const max = Math.max(...data.map((d) => d.crowd), 1);
  const formatted = data.map((d) => ({
    hour:    `${d.hour}:00`,
    crowd:   +(d.crowd / max).toFixed(2),
    weather: d.weather_score,
    event:   d.event_score,
  }));
  return (
    <ResponsiveContainer width="100%" height={260}>
      <RadarChart data={formatted} margin={{ top: 8, right: 24, left: 24, bottom: 8 }}>
        <PolarGrid stroke="var(--border)" />
        <PolarAngleAxis dataKey="hour" tick={{ fill: "#718096", fontSize: 11 }} />
        <PolarRadiusAxis angle={30} tick={{ fill: "#718096", fontSize: 10 }} domain={[0, 1]} />
        <Radar name="Crowd"   dataKey="crowd"   stroke="#4f8ef7" fill="#4f8ef7" fillOpacity={0.35} />
        <Radar name="Weather" dataKey="weather" stroke="#d69e2e" fill="#d69e2e" fillOpacity={0.25} />
        <Radar name="Event"   dataKey="event"   stroke="#38a169" fill="#38a169" fillOpacity={0.25} />
        <Tooltip {...DARK_TT} />
        <Legend wrapperStyle={{ fontSize: 12, color: "var(--text-sec)" }} />
      </RadarChart>
    </ResponsiveContainer>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────
export default function BIDashboard() {
  const [demo,    setDemo]    = useState({ gender: {}, age_groups: {} });
  const [hourly,  setHourly]  = useState([]);
  const [timeline, setTimeline] = useState([]);
  const [dwell,   setDwell]   = useState([]);
  const [peaks,   setPeaks]   = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([
      fetchDemographics(),
      fetchHourlyTraffic(24),
      fetchTimeline(60),
      fetchDwell(24, 300),
      fetchPeaks(),
    ]).then(([d, h, t, dw, p]) => {
      setDemo(d.data);
      setHourly(h.data);
      setTimeline(t.data);
      setDwell(dw.data);
      setPeaks(p.data);
    }).catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return <div style={{ padding: 32, color: "var(--text-sec)" }}>Loading analytics…</div>;
  }

  return (
    <div style={styles.page}>
      {/* Row 1: demographics */}
      <ChartCard title="Gender Distribution" style={{ gridArea: "gender" }}>
        <GenderPie data={demo.gender} />
      </ChartCard>
      <ChartCard title="Age Groups" style={{ gridArea: "age" }}>
        <AgePie data={demo.age_groups} />
      </ChartCard>

      {/* Row 2: traffic */}
      <ChartCard title="Hourly Traffic — Entries vs Exits (24 h)" style={{ gridArea: "hourly" }}>
        <HourlyBar data={hourly} />
      </ChartCard>
      <ChartCard title="Per-Minute IN / OUT (last 60 min)" style={{ gridArea: "timeline" }}>
        <TimelineLine data={timeline} />
      </ChartCard>

      {/* Row 3: dwell + radar */}
      <ChartCard title="Dwell Time Scatter by Age Group" style={{ gridArea: "dwell" }}>
        <DwellScatter data={dwell} />
      </ChartCard>
      <ChartCard title="Peak Hour Radar (crowd · weather · event)" style={{ gridArea: "radar" }}>
        <PeakRadar data={peaks} />
      </ChartCard>
    </div>
  );
}

const styles = {
  page: {
    display: "grid",
    gridTemplateAreas: `
      "gender  age"
      "hourly  hourly"
      "timeline timeline"
      "dwell   radar"
    `,
    gridTemplateColumns: "1fr 1fr",
    gap: 12,
    padding: 16,
    overflowY: "auto",
    height: "calc(100vh - 52px)",
  },
};
