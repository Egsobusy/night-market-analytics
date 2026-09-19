import { useEffect, useState } from "react";
import {
  BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
} from "recharts";
import { fetchDemographics, fetchDemographicSamples, fetchCameras } from "../api/http";
import PageHeader from "../components/PageHeader";

const COLORS = ["#4f8ef7", "#38a169", "#d69e2e", "#e53e3e", "#805ad5", "#dd6b20", "#319795", "#d53f8c"];
const GENDER_COLOR = { male: "#4f8ef7", female: "#d53f8c" };
const GENDER_LABEL = { male: "Male", female: "Female" };
// Stable display order for the age buckets the backend emits (young → old).
const AGE_ORDER = ["child", "teen", "young-adult", "adult", "middle-aged", "senior"];
// Emotion is reported as a 3-way valence; fixed order + colour.
const EMOTION_ORDER = ["positive", "neutral", "negative"];
const EMOTION_COLOR = { positive: "#38a169", neutral: "#718096", negative: "#e53e3e" };
const EMOTION_LABEL = { positive: "Positive", neutral: "Neutral", negative: "Negative" };
const WEATHER_OPTS = ["Clear", "Cloudy", "Rain", "Storm"];

// Format a Date as a *local* "YYYY-MM-DDTHH:mm" for a datetime-local input.
// (Date.toISOString() yields UTC, which the input then mis-reads as local —
// shifting the window by the timezone offset and hiding recent rows.)
const toLocalInput = (d) =>
  new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

const TT = {
  contentStyle: { background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 },
  labelStyle:   { color: "var(--text-sec)" },
  itemStyle:    { color: "var(--text-pri)" },
};
const AXIS = { fill: "#718096", fontSize: 11 };

export default function DemographicsPage() {
  const [cameras, setCameras]   = useState([]);
  const [streamId, setStreamId] = useState("");
  const [weather, setWeather]   = useState("");
  const [startDate, setStart]   = useState(() => {
    const d = new Date(); d.setDate(d.getDate() - 7); return toLocalInput(d);
  });
  const [endDate, setEnd]       = useState(() => toLocalInput(new Date()));

  const [demo, setDemo]       = useState({ gender: {}, age_groups: {}, emotions: {}, total: 0 });
  const [samples, setSamples] = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    fetchCameras().then(r => setCameras(r.data)).catch(() => {});
  }, []);

  const load = () => {
    setLoading(true);
    const params = {
      start: new Date(startDate).toISOString(),
      end:   new Date(endDate).toISOString(),
      ...(streamId ? { stream_id: streamId } : {}),
      ...(weather ? { weather } : {}),
    };
    // allSettled so one endpoint failing (e.g. before a backend rebuild adds
    // /demographics/samples) doesn't blank out the rest of the page.
    Promise.allSettled([
      fetchDemographics({ ...params }),
      fetchDemographicSamples({ ...params, limit: 48 }),
    ]).then(([d, sm]) => {
      if (d.status === "fulfilled") setDemo(d.value.data);
      setSamples(sm.status === "fulfilled" ? sm.value.data : []);
    }).finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const total = demo.total || 0;
  const genderData = Object.entries(demo.gender || {})
    .map(([name, value]) => ({ name, label: GENDER_LABEL[name] || name, value }));
  const ageData = AGE_ORDER
    .filter(k => demo.age_groups?.[k])
    .map(k => ({ name: k, value: demo.age_groups[k] }));
  const emotionData = EMOTION_ORDER
    .filter(k => demo.emotions?.[k])
    .map(k => ({ name: k, value: demo.emotions[k] }));

  return (
    <div style={s.page}>
      <PageHeader
        title="Demographics"
        subtitle="Estimated age, gender and emotion of people crossing the counting lines — sampled once per person. Accuracy is approximate."
      />

      {/* Filter bar */}
      <div className="card" style={s.filterBar}>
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
        <label style={s.label}>
          Weather
          <select style={s.select} value={weather} onChange={e => setWeather(e.target.value)}>
            <option value="">Any weather</option>
            {WEATHER_OPTS.map(w => <option key={w} value={w}>{w}</option>)}
          </select>
        </label>
        <button style={s.btn} onClick={load} disabled={loading}>
          {loading ? "Loading…" : "Apply"}
        </button>
      </div>

      {total === 0 && (
        <div className="card" style={s.notice}>
          No demographic samples in this window yet. People are analysed once each as
          they cross a counting line (requires the camera's <strong>Proof</strong> capture to be on).
        </div>
      )}

      {/* Top KPI + charts */}
      <div style={s.grid}>
        {/* People analysed */}
        <div className="card" style={s.kpiCard}>
          <div style={s.chartTitle}>People Analysed</div>
          <div style={s.kpiVal}>{total.toLocaleString()}</div>
          <div style={s.kpiSub}>unique people in range</div>
        </div>

        {/* Gender pie */}
        <div className="card" style={s.chartCard}>
          <div style={s.chartTitle}>Gender Split</div>
          {genderData.length === 0
            ? <div style={s.empty}>No data</div>
            : <ResponsiveContainer width="100%" height={230}>
                <PieChart margin={{ top: 16, right: 8, bottom: 0, left: 8 }}>
                  <Pie data={genderData} dataKey="value" nameKey="label" cx="50%" cy="48%" innerRadius={50} outerRadius={78} paddingAngle={3}
                       label={({ name, percent }) => `${GENDER_LABEL[name] || name} ${Math.round(percent * 100)}%`} labelLine={false}>
                    {genderData.map((d, i) => <Cell key={i} fill={GENDER_COLOR[d.name] || COLORS[i % COLORS.length]} />)}
                  </Pie>
                  <Legend verticalAlign="bottom" height={26} iconType="circle" wrapperStyle={{ fontSize: 12, color: "var(--text-sec)" }}
                          formatter={(_value, entry) => GENDER_LABEL[entry?.payload?.name] || entry?.payload?.name} />
                  <Tooltip {...TT} />
                </PieChart>
              </ResponsiveContainer>
          }
        </div>

        {/* Age bars */}
        <div className="card" style={{ ...s.chartCard, gridColumn: "1 / -1" }}>
          <div style={s.chartTitle}>Age Groups</div>
          {ageData.length === 0
            ? <div style={s.empty}>No data</div>
            : <ResponsiveContainer width="100%" height={230}>
                <BarChart data={ageData} margin={{ top: 4, right: 8, bottom: 4, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis dataKey="name" tick={AXIS} interval={0} />
                  <YAxis tick={AXIS} allowDecimals={false} />
                  <Tooltip {...TT} />
                  <Bar dataKey="value" name="People" radius={[3, 3, 0, 0]}>
                    {ageData.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
          }
        </div>

        {/* Emotion bars */}
        <div className="card" style={{ ...s.chartCard, gridColumn: "1 / -1" }}>
          <div style={s.chartTitle}>Emotion Distribution</div>
          {emotionData.length === 0
            ? <div style={s.empty}>No data</div>
            : <ResponsiveContainer width="100%" height={230}>
                <BarChart data={emotionData} margin={{ top: 4, right: 8, bottom: 4, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis dataKey="name" tick={AXIS} tickFormatter={n => EMOTION_LABEL[n] || n} />
                  <YAxis tick={AXIS} allowDecimals={false} />
                  <Tooltip {...TT} />
                  <Bar dataKey="value" name="People" radius={[3, 3, 0, 0]}>
                    {emotionData.map((d, i) => <Cell key={i} fill={EMOTION_COLOR[d.name] || COLORS[i % COLORS.length]} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
          }
        </div>
      </div>

      {/* Sample gallery */}
      <div className="card" style={s.galleryCard}>
        <div style={s.chartTitle}>Recent Samples</div>
        {samples.length === 0
          ? <div style={s.empty}>No sample crops yet</div>
          : <div style={s.gallery}>
              {samples.map(sm => (
                <div key={sm.id} style={s.sample} title={`${sm.stream_id} · #${sm.track_id}`}>
                  <img src={`/captures/${sm.image_path}`} alt="face" style={s.sampleImg} loading="lazy" />
                  <div style={s.sampleMeta}>
                    <span style={{ ...s.tag, color: GENDER_COLOR[sm.gender] || "var(--text-sec)", borderColor: GENDER_COLOR[sm.gender] || "var(--border)" }}>
                      {GENDER_LABEL[sm.gender] || "Unknown"}
                    </span>
                    <span style={s.tag}>{sm.age_group || "?"}</span>
                    <span style={{ ...s.tag, color: EMOTION_COLOR[sm.emotion] || "var(--text-sec)", borderColor: EMOTION_COLOR[sm.emotion] || "var(--border)" }}>
                      {EMOTION_LABEL[sm.emotion] || "?"}
                    </span>
                  </div>
                </div>
              ))}
            </div>
        }
      </div>
    </div>
  );
}

const s = {
  page:       { padding: 24, maxWidth: 1200, margin: "0 auto" },
  filterBar:  { display: "flex", alignItems: "flex-end", gap: 16, padding: 16, marginBottom: 20, flexWrap: "wrap" },
  label:      { display: "flex", flexDirection: "column", gap: 4, fontSize: 11, fontWeight: 600, color: "var(--text-sec)", textTransform: "uppercase", letterSpacing: "0.06em" },
  input:      { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "6px 8px", color: "var(--text-pri)", fontSize: 12 },
  select:     { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "6px 8px", color: "var(--text-pri)", fontSize: 12 },
  btn:        { background: "var(--accent)", color: "#fff", border: "none", borderRadius: 6, padding: "7px 18px", fontWeight: 600, fontSize: 13, cursor: "pointer", height: 32, alignSelf: "flex-end" },
  notice:     { padding: "12px 16px", marginBottom: 16, fontSize: 13, color: "var(--text-sec)", borderLeft: "3px solid var(--accent)" },
  grid:       { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 },
  kpiCard:    { padding: "14px 16px", display: "flex", flexDirection: "column", justifyContent: "center" },
  kpiVal:     { fontSize: 40, fontWeight: 700, fontFamily: "var(--font-mono)", color: "var(--accent)", lineHeight: 1.1 },
  kpiSub:     { fontSize: 12, color: "var(--text-muted)", marginTop: 4 },
  chartCard:  { padding: "14px 16px" },
  chartTitle: { fontSize: 12, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-sec)", marginBottom: 12 },
  empty:      { color: "var(--text-muted)", fontSize: 12, padding: "40px 0", textAlign: "center" },
  galleryCard:{ padding: "14px 16px", marginTop: 16 },
  gallery:    { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(140px, 1fr))", gap: 14 },
  sample:     { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 8, overflow: "hidden" },
  sampleImg:  { width: "100%", height: 150, objectFit: "cover", display: "block", background: "var(--bg-surface)" },
  sampleMeta: { display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "center", gap: 5, padding: "8px 6px", fontSize: 11, color: "var(--text-sec)" },
  tag:        { border: "1px solid var(--border)", borderRadius: 4, padding: "2px 6px", fontWeight: 600, whiteSpace: "nowrap" },
};
