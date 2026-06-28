import { useEffect, useState } from "react";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, Cell,
} from "recharts";
import { fetchComparison, fetchCameras } from "../api/http";
import PageHeader from "../components/PageHeader";

const COLORS = ["#4f8ef7", "#38a169", "#d69e2e", "#e53e3e", "#805ad5", "#dd6b20", "#319795"];
const TT = {
  contentStyle: { background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 },
  labelStyle:   { color: "var(--text-sec)" },
  itemStyle:    { color: "var(--text-pri)" },
};
const AXIS = { fill: "#718096", fontSize: 11 };

// The comparison dimensions the backend supports.
const DIMENSIONS = [
  { id: "weekday",   label: "Weekday vs Weekend" },
  { id: "dow",       label: "Day of week" },
  { id: "timeofday", label: "Time of day" },
  { id: "weather",   label: "Weather" },
];
// Metric: a fair per-hour rate, or raw totals.
const METRICS = [
  { id: "in_per_hour", label: "IN per active hour" },
  { id: "in",          label: "Total IN" },
  { id: "out",         label: "Total OUT" },
];

const toLocalInput = (d) =>
  new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

export default function ComparisonPage() {
  const [cameras, setCameras]   = useState([]);
  const [streamId, setStreamId] = useState("");
  const [dimension, setDim]     = useState("weekday");
  const [metric, setMetric]     = useState("in_per_hour");
  const [startDate, setStart]   = useState(() => {
    const d = new Date(); d.setDate(d.getDate() - 30); return toLocalInput(d);
  });
  const [endDate, setEnd]       = useState(() => toLocalInput(new Date()));

  const [groups, setGroups]   = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => { fetchCameras().then(r => setCameras(r.data)).catch(() => {}); }, []);

  const load = () => {
    setLoading(true);
    fetchComparison({
      dimension,
      start: new Date(startDate).toISOString(),
      end:   new Date(endDate).toISOString(),
      ...(streamId ? { stream_id: streamId } : {}),
    })
      .then(r => setGroups(r.data.groups || []))
      .catch(() => setGroups([]))
      .finally(() => setLoading(false));
  };

  // Reload whenever the dimension changes (the chart is the whole point of the page).
  useEffect(() => { load(); }, [dimension]); // eslint-disable-line react-hooks/exhaustive-deps

  const metricLabel = METRICS.find(m => m.id === metric)?.label || metric;
  const maxVal = Math.max(1, ...groups.map(g => g[metric] || 0));

  // A one-line headline: biggest vs smallest bucket on the chosen metric.
  let headline = null;
  if (groups.length >= 2) {
    const sorted = [...groups].sort((a, b) => (b[metric] || 0) - (a[metric] || 0));
    const top = sorted[0], bot = sorted[sorted.length - 1];
    const ratio = bot[metric] ? (top[metric] / bot[metric]) : 0;
    headline = { top, bot, ratio };
  }

  return (
    <div style={s.page}>
      <PageHeader
        title="Comparison"
        subtitle="Compare footfall across weekday/weekend, day of week, time of day or weather. Per-hour rates make groups of different length comparable."
      />

      {/* Controls */}
      <div className="card" style={s.filterBar}>
        <label style={s.label}>
          Compare by
          <select style={s.select} value={dimension} onChange={e => setDim(e.target.value)}>
            {DIMENSIONS.map(d => <option key={d.id} value={d.id}>{d.label}</option>)}
          </select>
        </label>
        <label style={s.label}>
          Metric
          <select style={s.select} value={metric} onChange={e => setMetric(e.target.value)}>
            {METRICS.map(m => <option key={m.id} value={m.id}>{m.label}</option>)}
          </select>
        </label>
        <label style={s.label}>
          From
          <input type="datetime-local" style={s.input} value={startDate} onChange={e => setStart(e.target.value)} />
        </label>
        <label style={s.label}>
          To
          <input type="datetime-local" style={s.input} value={endDate} onChange={e => setEnd(e.target.value)} />
        </label>
        <label style={s.label}>
          Camera
          <select style={s.select} value={streamId} onChange={e => setStreamId(e.target.value)}>
            <option value="">All cameras</option>
            {cameras.map(c => <option key={c.id} value={c.name}>{c.name}</option>)}
          </select>
        </label>
        <button style={s.btn} onClick={load} disabled={loading}>
          {loading ? "Loading…" : "Apply"}
        </button>
      </div>

      {headline && (
        <div className="card" style={s.headline}>
          <strong style={{ color: "var(--accent)" }}>{headline.top.group}</strong> has the highest
          {" "}{metricLabel.toLowerCase()} ({headline.top[metric].toLocaleString()})
          {headline.ratio > 1.05 && (
            <> — <strong>{headline.ratio.toFixed(1)}×</strong> that of{" "}
              <strong>{headline.bot.group}</strong> ({headline.bot[metric].toLocaleString()})</>
          )}.
        </div>
      )}

      {/* Chart */}
      <div className="card" style={s.chartCard}>
        <div style={s.chartTitle}>{metricLabel} by {DIMENSIONS.find(d => d.id === dimension)?.label}</div>
        {groups.length === 0
          ? <div style={s.empty}>No data in this window</div>
          : <ResponsiveContainer width="100%" height={300}>
              <BarChart data={groups} margin={{ top: 8, right: 8, bottom: 8, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis dataKey="group" tick={AXIS} />
                <YAxis tick={AXIS} allowDecimals={false} />
                <Tooltip {...TT} />
                <Bar dataKey={metric} name={metricLabel} radius={[3, 3, 0, 0]}>
                  {groups.map((g, i) => (
                    <Cell key={i} fill={COLORS[i % COLORS.length]}
                          fillOpacity={0.45 + 0.55 * ((g[metric] || 0) / maxVal)} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
        }
      </div>

      {/* Table */}
      {groups.length > 0 && (
        <div className="card" style={s.tableCard}>
          <table style={s.table}>
            <thead>
              <tr>
                <th style={s.th}>Group</th>
                <th style={s.thR}>IN</th>
                <th style={s.thR}>OUT</th>
                <th style={s.thR}>Active hours</th>
                <th style={s.thR}>IN / hour</th>
              </tr>
            </thead>
            <tbody>
              {groups.map((g, i) => (
                <tr key={i}>
                  <td style={s.td}><span style={{ ...s.dot, background: COLORS[i % COLORS.length] }} />{g.group}</td>
                  <td style={s.tdR}>{g.in.toLocaleString()}</td>
                  <td style={s.tdR}>{g.out.toLocaleString()}</td>
                  <td style={s.tdR}>{g.active_hours.toLocaleString()}</td>
                  <td style={{ ...s.tdR, fontWeight: 700, color: "var(--text-pri)" }}>{g.in_per_hour.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

const s = {
  page:       { padding: 24, maxWidth: 1100, margin: "0 auto" },
  filterBar:  { display: "flex", alignItems: "flex-end", gap: 16, padding: 16, marginBottom: 16, flexWrap: "wrap" },
  label:      { display: "flex", flexDirection: "column", gap: 4, fontSize: 11, fontWeight: 600, color: "var(--text-sec)", textTransform: "uppercase", letterSpacing: "0.06em" },
  input:      { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "6px 8px", color: "var(--text-pri)", fontSize: 12 },
  select:     { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "6px 8px", color: "var(--text-pri)", fontSize: 12 },
  btn:        { background: "var(--accent)", color: "#fff", border: "none", borderRadius: 6, padding: "7px 18px", fontWeight: 600, fontSize: 13, cursor: "pointer", height: 32, alignSelf: "flex-end" },
  headline:   { padding: "12px 16px", marginBottom: 16, fontSize: 14, color: "var(--text-sec)", borderLeft: "3px solid var(--accent)" },
  chartCard:  { padding: "14px 16px", marginBottom: 16 },
  chartTitle: { fontSize: 12, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-sec)", marginBottom: 12 },
  empty:      { color: "var(--text-muted)", fontSize: 12, padding: "60px 0", textAlign: "center" },
  tableCard:  { padding: "8px 16px 14px" },
  table:      { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th:         { textAlign: "left",  padding: "10px 8px", color: "var(--text-sec)", fontSize: 11, textTransform: "uppercase", letterSpacing: "0.05em", borderBottom: "1px solid var(--border)" },
  thR:        { textAlign: "right", padding: "10px 8px", color: "var(--text-sec)", fontSize: 11, textTransform: "uppercase", letterSpacing: "0.05em", borderBottom: "1px solid var(--border)" },
  td:         { textAlign: "left",  padding: "9px 8px", color: "var(--text-sec)", borderBottom: "1px solid var(--border)" },
  tdR:        { textAlign: "right", padding: "9px 8px", color: "var(--text-sec)", borderBottom: "1px solid var(--border)", fontFamily: "var(--font-mono)" },
  dot:        { display: "inline-block", width: 9, height: 9, borderRadius: 2, marginRight: 8, verticalAlign: "middle" },
};
