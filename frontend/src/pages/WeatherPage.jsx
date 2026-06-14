import { useEffect, useState } from "react";
import { fetchWeatherCurrent, fetchWeatherHistory } from "../api/http";
import { WEATHER_META } from "../components/WeatherBadge";
import PageHeader from "../components/PageHeader";

const RANGES = [
  { value: 24,  label: "Last 24h" },
  { value: 168, label: "Last 7d" },
  { value: 720, label: "Last 30d" },
];

function fmt(iso) {
  return iso ? new Date(iso).toLocaleString([], { dateStyle: "short", timeStyle: "short" }) : "—";
}

function duration(startIso, endIso) {
  const a = new Date(startIso).getTime();
  const b = endIso ? new Date(endIso).getTime() : Date.now();
  const mins = Math.max(0, Math.round((b - a) / 60000));
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60), m = mins % 60;
  return m ? `${h}h ${m}m` : `${h}h`;
}

export default function WeatherPage() {
  const [current, setCurrent] = useState(null);
  const [history, setHistory] = useState([]);
  const [hours, setHours]     = useState(168);
  const [loaded, setLoaded]   = useState(false);

  useEffect(() => {
    fetchWeatherCurrent().then(r => setCurrent(r.data)).catch(() => {});
  }, []);

  useEffect(() => {
    setLoaded(false);
    fetchWeatherHistory({ hours })
      .then(r => setHistory(r.data))
      .catch(() => setHistory([]))
      .finally(() => setLoaded(true));
  }, [hours]);

  const meta = current ? (WEATHER_META[current.weather_type] || {}) : {};

  return (
    <div style={s.page}>
      <PageHeader
        title="Weather"
        subtitle="Current conditions and the recorded weather intervals — auto-logged from Open-Meteo, used to filter analytics by weather."
      />

      <div className="card" style={s.currentCard}>
        <div style={s.sectionTitle}>Current</div>
        {current ? (
          <div style={s.currentRow}>
            <span style={{ fontSize: 34 }}>{meta.icon || "🌡️"}</span>
            <div>
              <div style={{ fontSize: 20, fontWeight: 700, color: meta.color || "var(--text-pri)" }}>
                {current.weather_type}
              </div>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                {current.temperature_c != null ? `${Math.round(current.temperature_c)}°C · ` : ""}
                since {fmt(current.start_time)} ({duration(current.start_time, null)})
              </div>
            </div>
          </div>
        ) : (
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            No weather recorded yet — the poller logs the first reading within a few minutes (needs internet).
          </div>
        )}
      </div>

      <div className="card" style={s.histCard}>
        <div style={s.histHead}>
          <div style={s.sectionTitle}>Recorded intervals</div>
          <select style={s.select} value={hours} onChange={e => setHours(Number(e.target.value))}>
            {RANGES.map(r => <option key={r.value} value={r.value}>{r.label}</option>)}
          </select>
        </div>
        <table style={s.table}>
          <thead>
            <tr>
              <th style={s.th}>Weather</th>
              <th style={s.th}>Start</th>
              <th style={s.th}>End</th>
              <th style={s.th}>Duration</th>
              <th style={s.th}>Temp</th>
            </tr>
          </thead>
          <tbody>
            {history.map(r => {
              const m = WEATHER_META[r.weather_type] || {};
              return (
                <tr key={r.id} style={s.tr}>
                  <td style={s.td}>
                    <span style={{ marginRight: 6 }}>{m.icon || "🌡️"}</span>
                    <span style={{ color: m.color || "var(--text-pri)", fontWeight: 600 }}>{r.weather_type}</span>
                    {r.end_time == null && <span style={s.nowTag}>now</span>}
                  </td>
                  <td style={s.td}>{fmt(r.start_time)}</td>
                  <td style={s.td}>{r.end_time ? fmt(r.end_time) : "—"}</td>
                  <td style={s.td}>{duration(r.start_time, r.end_time)}</td>
                  <td style={s.td}>{r.temperature_c != null ? `${Math.round(r.temperature_c)}°C` : "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {loaded && history.length === 0 && (
          <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "12px 0" }}>
            No intervals recorded in this range.
          </div>
        )}
      </div>
    </div>
  );
}

const s = {
  page:         { padding: 24, maxWidth: 880, margin: "0 auto", display: "flex", flexDirection: "column", gap: 16 },
  currentCard:  { padding: 18 },
  histCard:     { padding: 18 },
  sectionTitle: { fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-sec)", marginBottom: 10 },
  currentRow:   { display: "flex", alignItems: "center", gap: 16 },
  histHead:     { display: "flex", alignItems: "center", justifyContent: "space-between" },
  select:       { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "5px 8px", color: "var(--text-pri)", fontSize: 12 },
  table:        { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th:           { textAlign: "left", padding: "8px 6px", fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.05em", color: "var(--text-muted)", borderBottom: "1px solid var(--border)" },
  tr:           {},
  td:           { padding: "8px 6px", borderBottom: "1px solid var(--border)", color: "var(--text-sec)" },
  nowTag:       { marginLeft: 8, fontSize: 10, fontWeight: 700, color: "var(--success)", background: "var(--success-soft)", padding: "1px 6px", borderRadius: 4 },
};
