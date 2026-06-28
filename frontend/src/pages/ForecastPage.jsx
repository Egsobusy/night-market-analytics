import { useEffect, useState } from "react";
import {
  ComposedChart, Area, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
} from "recharts";
import { fetchForecast, fetchCameras } from "../api/http";
import PageHeader from "../components/PageHeader";

const TT = {
  contentStyle: { background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 },
  labelStyle:   { color: "var(--text-sec)" },
  itemStyle:    { color: "var(--text-pri)" },
};
const AXIS = { fill: "#718096", fontSize: 11 };
const DOW = [
  { id: 1, label: "Monday" }, { id: 2, label: "Tuesday" }, { id: 3, label: "Wednesday" },
  { id: 4, label: "Thursday" }, { id: 5, label: "Friday" }, { id: 6, label: "Saturday" },
  { id: 0, label: "Sunday" },
];

export default function ForecastPage() {
  const [cameras, setCameras]   = useState([]);
  const [streamId, setStreamId] = useState("");
  const [weekday, setWeekday]   = useState(""); // "" = today (backend default)
  const [data, setData]         = useState({ dow_label: "", hours: [], total_predicted: 0 });
  const [loading, setLoading]   = useState(false);

  useEffect(() => { fetchCameras().then(r => setCameras(r.data)).catch(() => {}); }, []);

  const load = () => {
    setLoading(true);
    fetchForecast({
      ...(weekday !== "" ? { weekday } : {}),
      ...(streamId ? { stream_id: streamId } : {}),
    })
      .then(r => setData(r.data))
      .catch(() => setData({ dow_label: "", hours: [], total_predicted: 0 }))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, [weekday, streamId]); // eslint-disable-line react-hooks/exhaustive-deps

  const chart = (data.hours || []).map(h => ({
    hour: `${String(h.hour).padStart(2, "0")}:00`,
    predicted: h.predicted,
    band: [h.lo, h.hi],   // recharts Area range → ±1σ shaded band
    samples: h.samples,
  }));
  const peak = (data.hours || []).reduce((m, h) => (h.predicted > (m?.predicted ?? -1) ? h : m), null);
  const maxSamples = Math.max(0, ...(data.hours || []).map(h => h.samples));

  return (
    <div style={s.page}>
      <PageHeader
        title="Forecast"
        subtitle="Expected hourly footfall, as the historical mean per weekday × hour with a ±1σ band (a seasonal-naïve baseline). Useful for staffing and vendor planning."
      />

      <div className="card" style={s.filterBar}>
        <label style={s.label}>
          Day
          <select style={s.select} value={weekday} onChange={e => setWeekday(e.target.value)}>
            <option value="">Today ({data.dow_label || "…"})</option>
            {DOW.map(d => <option key={d.id} value={d.id}>{d.label}</option>)}
          </select>
        </label>
        <label style={s.label}>
          Camera
          <select style={s.select} value={streamId} onChange={e => setStreamId(e.target.value)}>
            <option value="">All cameras</option>
            {cameras.map(c => <option key={c.id} value={c.name}>{c.name}</option>)}
          </select>
        </label>
        <button style={s.btn} onClick={load} disabled={loading}>{loading ? "Loading…" : "Refresh"}</button>
      </div>

      <div style={s.kpiRow}>
        <div className="card" style={s.kpiCard}>
          <div style={s.kpiLabel}>Predicted entries · {data.dow_label}</div>
          <div style={s.kpiVal}>{(data.total_predicted || 0).toLocaleString()}</div>
          <div style={s.kpiSub}>summed over the day</div>
        </div>
        <div className="card" style={s.kpiCard}>
          <div style={s.kpiLabel}>Predicted peak hour</div>
          <div style={s.kpiVal}>{peak ? `${String(peak.hour).padStart(2, "0")}:00` : "—"}</div>
          <div style={s.kpiSub}>{peak ? `~${peak.predicted.toLocaleString()} IN/hour` : ""}</div>
        </div>
      </div>

      <div className="card" style={s.chartCard}>
        <div style={s.chartTitle}>Predicted IN per hour — {data.dow_label}</div>
        {chart.length === 0 || (data.total_predicted || 0) === 0
          ? <div style={s.empty}>Not enough history to forecast this day yet</div>
          : <ResponsiveContainer width="100%" height={320}>
              <ComposedChart data={chart} margin={{ top: 8, right: 8, bottom: 8, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis dataKey="hour" tick={AXIS} interval={1} />
                <YAxis tick={AXIS} allowDecimals={false} />
                <Tooltip {...TT} />
                <Area type="monotone" dataKey="band" name="±1σ range" stroke="none"
                      fill="#4f8ef7" fillOpacity={0.15} />
                <Line type="monotone" dataKey="predicted" name="Predicted IN"
                      stroke="#4f8ef7" strokeWidth={2} dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
        }
        {maxSamples <= 2 && chart.length > 0 && (
          <div style={s.note}>
            Note: only {maxSamples} matching day(s) of history — the band is wide and the
            forecast coarse. It tightens as more data accumulates.
          </div>
        )}
      </div>
    </div>
  );
}

const s = {
  page:       { padding: 24, maxWidth: 1000, margin: "0 auto" },
  filterBar:  { display: "flex", alignItems: "flex-end", gap: 16, padding: 16, marginBottom: 16, flexWrap: "wrap" },
  label:      { display: "flex", flexDirection: "column", gap: 4, fontSize: 11, fontWeight: 600, color: "var(--text-sec)", textTransform: "uppercase", letterSpacing: "0.06em" },
  select:     { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "6px 8px", color: "var(--text-pri)", fontSize: 12 },
  btn:        { background: "var(--accent)", color: "#fff", border: "none", borderRadius: 6, padding: "7px 18px", fontWeight: 600, fontSize: 13, cursor: "pointer", height: 32, alignSelf: "flex-end" },
  kpiRow:     { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16, marginBottom: 16 },
  kpiCard:    { padding: "14px 16px" },
  kpiLabel:   { fontSize: 11, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--text-sec)" },
  kpiVal:     { fontSize: 34, fontWeight: 700, fontFamily: "var(--font-mono)", color: "var(--accent)", lineHeight: 1.2 },
  kpiSub:     { fontSize: 12, color: "var(--text-muted)" },
  chartCard:  { padding: "14px 16px" },
  chartTitle: { fontSize: 12, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-sec)", marginBottom: 12 },
  empty:      { color: "var(--text-muted)", fontSize: 12, padding: "60px 0", textAlign: "center" },
  note:       { marginTop: 10, fontSize: 12, color: "var(--text-muted)", fontStyle: "italic" },
};
