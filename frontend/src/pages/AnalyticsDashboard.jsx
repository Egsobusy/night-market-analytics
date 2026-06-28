import { useEffect, useState } from "react";
import {
  BarChart, Bar, LineChart, Line, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
} from "recharts";
import {
  fetchHourlyTraffic, fetchTimeline, fetchDemographics, fetchZones, fetchCameras,
  fetchCalendar, fetchWeatherTraffic, fetchDwellHistogram,
} from "../api/http";
import PageHeader from "../components/PageHeader";

const COLORS = ["#4f8ef7", "#38a169", "#d69e2e", "#e53e3e", "#805ad5", "#dd6b20"];
const WEATHER_COLOR = { Clear: "#4f8ef7", Cloudy: "#a0aec0", Rain: "#3182ce", Storm: "#805ad5", Fog: "#718096" };

// Calendar heatmap (weekday × hour-of-day). Module-level so it never remounts.
function CalendarHeatmap({ matrix, max, dowLabels }) {
  if (!matrix || !matrix.length) return <div style={s.empty}>No data</div>;
  const color = (v) => {
    if (!v || !max) return "var(--bg-base)";
    const t = Math.pow(v / max, 0.55);            // gamma so low cells stay visible
    return `rgba(79, 142, 247, ${0.12 + t * 0.88})`;
  };
  const hourTicks = [0, 3, 6, 9, 12, 15, 18, 21];
  return (
    <div style={{ overflowX: "auto" }}>
      <div style={{ display: "grid", gridTemplateColumns: "34px repeat(24, 1fr)", gap: 2, minWidth: 560 }}>
        <div />
        {Array.from({ length: 24 }, (_, h) => (
          <div key={h} style={s.calHourLbl}>{hourTicks.includes(h) ? h : ""}</div>
        ))}
        {matrix.map((row, d) => (
          <CalRow key={d} label={dowLabels?.[d] ?? d} row={row} color={color} />
        ))}
      </div>
    </div>
  );
}
function CalRow({ label, row, color }) {
  return (
    <>
      <div style={s.calDowLbl}>{label}</div>
      {row.map((v, h) => (
        <div key={h} title={`${label} ${String(h).padStart(2, "0")}:00 — ${v.toLocaleString()} IN`}
             style={{ ...s.calCell, background: color(v) }} />
      ))}
    </>
  );
}
const TT = {
  contentStyle: { background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 },
  labelStyle:   { color: "var(--text-sec)" },
  itemStyle:    { color: "var(--text-pri)" },
};
const AXIS = { fill: "#718096", fontSize: 11 };

function fmt(dt) {
  if (!dt) return "";
  return new Date(dt).toLocaleDateString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

// Format a Date as a *local* "YYYY-MM-DDTHH:mm" for a datetime-local input.
// (toISOString() is UTC; the input mis-reads it as local and shifts the window
// by the timezone offset, hiding recent rows — BI uses hours= so was unaffected.)
const toLocalInput = (d) =>
  new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

export default function AnalyticsDashboard() {
  const [cameras, setCameras]   = useState([]);
  const [streamId, setStreamId] = useState("");
  const [startDate, setStart]   = useState(() => {
    const d = new Date(); d.setDate(d.getDate() - 7); return toLocalInput(d);
  });
  const [endDate, setEnd]       = useState(() => toLocalInput(new Date()));

  const [hourly, setHourly]     = useState([]);
  const [timeline, setTimeline] = useState([]);
  const [demo, setDemo]         = useState({ gender: {}, age_groups: {} });
  const [zones, setZones]       = useState([]);
  const [calendar, setCalendar] = useState({ matrix: [], max: 0, dow_labels: [] });
  const [weatherT, setWeatherT] = useState([]);
  const [dwell, setDwell]       = useState({ buckets: [], avg_secs: 0, median_secs: 0, total_tracks: 0 });
  const [loading, setLoading]   = useState(false);

  useEffect(() => {
    fetchCameras().then(r => setCameras(r.data)).catch(() => {});
  }, []);

  const load = () => {
    setLoading(true);
    const params = {
      start: new Date(startDate).toISOString(),
      end:   new Date(endDate).toISOString(),
      ...(streamId ? { stream_id: streamId } : {}),
    };
    Promise.all([
      fetchHourlyTraffic({ ...params, hours: 24 * 8 }),
      fetchTimeline({ ...params, minutes: 60 * 24 * 8 }),
      fetchDemographics({ ...params, hours: 24 * 8 }),
      fetchZones({ ...params, hours: 24 * 8 }),
      fetchCalendar({ ...params, hours: 24 * 30 }),
      fetchWeatherTraffic({ ...params, hours: 24 * 30 }),
      fetchDwellHistogram({ ...params }),
    ]).then(([h, t, d, z, cal, wt, dw]) => {
      setHourly(h.data.map(r => ({ ...r, hour: new Date(r.hour).toLocaleDateString("en-US", { month: "short", day: "numeric", hour: "2-digit" }) })));
      setTimeline(t.data.map(r => ({ ...r, ts: new Date(r.ts).toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) })));
      setDemo(d.data);
      setZones(z.data);
      setCalendar(cal.data);
      setWeatherT(wt.data);
      setDwell(dw.data);
    }).catch(console.error).finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const genderData = Object.entries(demo.gender || {}).map(([name, value]) => ({ name, value }));
  const ageData    = Object.entries(demo.age_groups || {}).map(([name, value]) => ({ name, value }));

  // Aggregate zone IN vs OUT for bar chart
  const zoneMap = {};
  zones.forEach(z => {
    if (!zoneMap[z.zone_id]) zoneMap[z.zone_id] = { zone: z.zone_id, in: 0, out: 0 };
    zoneMap[z.zone_id][z.direction] = z.total;
  });
  const zoneData = Object.values(zoneMap);

  // Cumulative net flow (IN − OUT) across the window — a proxy for how the
  // occupancy builds and drains through the evening. Lines aren't strict
  // entry/exit gates, so it's labelled "net flow", not "people inside".
  let running = 0;
  const occupancy = timeline.map(r => {
    running += (r.in || 0) - (r.out || 0);
    return { ts: r.ts, net: running };
  });
  const totalIn  = timeline.reduce((a, r) => a + (r.in || 0), 0);
  const totalOut = timeline.reduce((a, r) => a + (r.out || 0), 0);
  const netFlow  = totalIn - totalOut;

  const weatherData = (weatherT || []).map(w => ({
    weather: w.weather, in: w.in, out: w.out, in_per_hour: w.in_per_hour,
  }));

  const fmtDur = (s) => (s >= 60 ? `${Math.floor(s / 60)}m ${Math.round(s % 60)}s` : `${Math.round(s)}s`);

  return (
    <div style={s.page}>
      <PageHeader
        title="Analytics Explorer"
        subtitle="Query historical traffic, crossings and demographics by time range and camera."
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
        <button style={s.btn} onClick={load} disabled={loading}>
          {loading ? "Loading…" : "Apply"}
        </button>
      </div>

      {/* Charts grid */}
      <div style={s.grid}>

        {/* Hourly traffic */}
        <div className="card" style={s.chartCard}>
          <div style={s.chartTitle}>Hourly Traffic</div>
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={hourly} margin={{ top: 4, right: 8, bottom: 40, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis dataKey="hour" tick={{ ...AXIS, angle: -35, textAnchor: "end" }} interval="preserveStartEnd" />
              <YAxis tick={AXIS} />
              <Tooltip {...TT} />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="entries" name="IN"  fill={COLORS[1]} radius={[2,2,0,0]} />
              <Bar dataKey="exits"   name="OUT" fill={COLORS[3]} radius={[2,2,0,0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>

        {/* Timeline */}
        <div className="card" style={s.chartCard}>
          <div style={s.chartTitle}>IN / OUT Timeline</div>
          <ResponsiveContainer width="100%" height={220}>
            <LineChart data={timeline} margin={{ top: 4, right: 8, bottom: 40, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis dataKey="ts" tick={{ ...AXIS, angle: -35, textAnchor: "end" }} interval="preserveStartEnd" />
              <YAxis tick={AXIS} />
              <Tooltip {...TT} />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Line type="monotone" dataKey="in"  name="IN"  stroke={COLORS[1]} dot={false} strokeWidth={1.5} />
              <Line type="monotone" dataKey="out" name="OUT" stroke={COLORS[3]} dot={false} strokeWidth={1.5} />
            </LineChart>
          </ResponsiveContainer>
        </div>

        {/* Gender pie */}
        <div className="card" style={s.chartCard}>
          <div style={s.chartTitle}>Gender Split</div>
          {genderData.length === 0
            ? <div style={s.empty}>No demographic data</div>
            : <ResponsiveContainer width="100%" height={220}>
                <PieChart>
                  <Pie data={genderData} dataKey="value" nameKey="name" cx="50%" cy="50%" innerRadius={55} outerRadius={80} paddingAngle={3} label={({ name, percent }) => `${name} ${(percent * 100).toFixed(0)}%`} labelLine={false}>
                    {genderData.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                  </Pie>
                  <Tooltip {...TT} />
                </PieChart>
              </ResponsiveContainer>
          }
        </div>

        {/* Age pie */}
        <div className="card" style={s.chartCard}>
          <div style={s.chartTitle}>Age Groups</div>
          {ageData.length === 0
            ? <div style={s.empty}>No demographic data</div>
            : <ResponsiveContainer width="100%" height={220}>
                <PieChart>
                  <Pie data={ageData} dataKey="value" nameKey="name" cx="50%" cy="50%" innerRadius={55} outerRadius={80} paddingAngle={3} label={({ name, percent }) => `${name} ${(percent * 100).toFixed(0)}%`} labelLine={false}>
                    {ageData.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                  </Pie>
                  <Tooltip {...TT} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                </PieChart>
              </ResponsiveContainer>
          }
        </div>

        {/* Zone counts */}
        <div className="card" style={{ ...s.chartCard, gridColumn: "1 / -1" }}>
          <div style={s.chartTitle}>Zone Crossings</div>
          {zoneData.length === 0
            ? <div style={s.empty}>No zone data in this window</div>
            : <ResponsiveContainer width="100%" height={200}>
                <BarChart data={zoneData} margin={{ top: 4, right: 8, bottom: 8, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis dataKey="zone" tick={AXIS} />
                  <YAxis tick={AXIS} />
                  <Tooltip {...TT} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="in"  name="IN"  fill={COLORS[1]} radius={[2,2,0,0]} />
                  <Bar dataKey="out" name="OUT" fill={COLORS[3]} radius={[2,2,0,0]} />
                </BarChart>
              </ResponsiveContainer>
          }
        </div>

        {/* Calendar heatmap (weekday × hour) */}
        <div className="card" style={{ ...s.chartCard, gridColumn: "1 / -1" }}>
          <div style={s.chartTitle}>
            Footfall Calendar — weekday × hour ({calendar.tz || "local"})
          </div>
          <CalendarHeatmap matrix={calendar.matrix} max={calendar.max} dowLabels={calendar.dow_labels} />
        </div>

        {/* Cumulative net flow (occupancy proxy) */}
        <div className="card" style={{ ...s.chartCard, gridColumn: "1 / -1" }}>
          <div style={s.netHead}>
            <div style={s.chartTitle}>Cumulative Net Flow (IN − OUT)</div>
            <div style={s.netKpi}>
              <span style={{ color: COLORS[1] }}>IN {totalIn.toLocaleString()}</span>
              <span style={{ color: COLORS[3] }}>OUT {totalOut.toLocaleString()}</span>
              <span style={{ color: netFlow >= 0 ? COLORS[1] : COLORS[3], fontWeight: 700 }}>
                NET {netFlow >= 0 ? "+" : ""}{netFlow.toLocaleString()}
              </span>
            </div>
          </div>
          {occupancy.length === 0
            ? <div style={s.empty}>No data in this window</div>
            : <ResponsiveContainer width="100%" height={200}>
                <LineChart data={occupancy} margin={{ top: 4, right: 8, bottom: 40, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis dataKey="ts" tick={{ ...AXIS, angle: -35, textAnchor: "end" }} interval="preserveStartEnd" />
                  <YAxis tick={AXIS} />
                  <Tooltip {...TT} />
                  <Line type="monotone" dataKey="net" name="Net (IN−OUT)" stroke={COLORS[0]} dot={false} strokeWidth={1.5} />
                </LineChart>
              </ResponsiveContainer>
          }
        </div>

        {/* Footfall vs weather */}
        <div className="card" style={{ ...s.chartCard, gridColumn: "1 / -1" }}>
          <div style={s.chartTitle}>Footfall by Weather (IN per active hour)</div>
          {weatherData.length === 0
            ? <div style={s.empty}>No weather-tagged traffic in this window</div>
            : <ResponsiveContainer width="100%" height={200}>
                <BarChart data={weatherData} margin={{ top: 4, right: 8, bottom: 8, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis dataKey="weather" tick={AXIS} />
                  <YAxis tick={AXIS} />
                  <Tooltip {...TT} />
                  <Bar dataKey="in_per_hour" name="IN / hour" radius={[3, 3, 0, 0]}>
                    {weatherData.map((d, i) => <Cell key={i} fill={WEATHER_COLOR[d.weather] || COLORS[i % COLORS.length]} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
          }
        </div>

        {/* Dwell-time distribution */}
        <div className="card" style={{ ...s.chartCard, gridColumn: "1 / -1" }}>
          <div style={s.netHead}>
            <div style={s.chartTitle}>Dwell-time Distribution (time in view per person)</div>
            <div style={s.netKpi}>
              <span>median <b style={{ color: "var(--text-pri)" }}>{fmtDur(dwell.median_secs || 0)}</b></span>
              <span>avg <b style={{ color: "var(--text-pri)" }}>{fmtDur(dwell.avg_secs || 0)}</b></span>
              <span>{(dwell.total_tracks || 0).toLocaleString()} tracks</span>
            </div>
          </div>
          {(dwell.buckets || []).length === 0 || !dwell.total_tracks
            ? <div style={s.empty}>No tracking data in this window</div>
            : <ResponsiveContainer width="100%" height={200}>
                <BarChart data={dwell.buckets} margin={{ top: 4, right: 8, bottom: 4, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis dataKey="bucket" tick={AXIS} />
                  <YAxis tick={AXIS} allowDecimals={false} />
                  <Tooltip {...TT} />
                  <Bar dataKey="count" name="People" fill={COLORS[4]} radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
          }
        </div>

      </div>
    </div>
  );
}

const s = {
  page:       { padding: 24, maxWidth: 1200, margin: "0 auto" },
  heading:    { fontSize: 20, fontWeight: 700, marginBottom: 16, color: "var(--text-pri)" },
  filterBar:  { display: "flex", alignItems: "flex-end", gap: 16, padding: 16, marginBottom: 20, flexWrap: "wrap" },
  label:      { display: "flex", flexDirection: "column", gap: 4, fontSize: 11, fontWeight: 600, color: "var(--text-sec)", textTransform: "uppercase", letterSpacing: "0.06em" },
  input:      { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "6px 8px", color: "var(--text-pri)", fontSize: 12 },
  select:     { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "6px 8px", color: "var(--text-pri)", fontSize: 12 },
  btn:        { background: "var(--accent)", color: "#fff", border: "none", borderRadius: 6, padding: "7px 18px", fontWeight: 600, fontSize: 13, cursor: "pointer", height: 32, alignSelf: "flex-end" },
  grid:       { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 },
  chartCard:  { padding: "14px 16px" },
  chartTitle: { fontSize: 12, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-sec)", marginBottom: 12 },
  empty:      { color: "var(--text-muted)", fontSize: 12, padding: "40px 0", textAlign: "center" },
  netHead:    { display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 },
  netKpi:     { display: "flex", gap: 14, fontSize: 13, fontFamily: "var(--font-mono)", marginBottom: 12 },
  calCell:    { height: 16, borderRadius: 2 },
  calHourLbl: { fontSize: 9, color: "var(--text-muted)", textAlign: "center", lineHeight: "12px" },
  calDowLbl:  { fontSize: 10, color: "var(--text-sec)", display: "flex", alignItems: "center", justifyContent: "flex-end", paddingRight: 6 },
};
