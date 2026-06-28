import { useEffect, useState, useCallback } from "react";
import { fetchCameras, fetchReportSummary } from "../api/http";
import PageHeader from "../components/PageHeader";

const GRANS = [
  { value: "day",   label: "Daily" },
  { value: "week",  label: "Weekly" },
  { value: "month", label: "Monthly" },
  { value: "year",  label: "Yearly" },
];

const RANGES = [
  { value: "168",  label: "Last 7d" },
  { value: "720",  label: "Last 30d" },
  { value: "2160", label: "Last 90d" },
  { value: "8760", label: "Last 1y" },
  { value: "custom", label: "Custom" },
];

const WEATHERS = ["", "Clear", "Cloudy", "Rain", "Storm"];
const CLASSES = ["person", "car", "motorcycle"];

function fmtPeriod(iso, gran) {
  const d = new Date(iso);
  if (gran === "year")  return String(d.getFullYear());
  if (gran === "month") return d.toLocaleDateString([], { year: "numeric", month: "short" });
  if (gran === "week")  return "Week of " + d.toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" });
  return d.toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" });
}

function cls(row, c, dir) {
  return row.by_class?.[c]?.[dir] ?? 0;
}

export default function ReportsPage() {
  const [cameras, setCameras] = useState([]);
  const [gran, setGran]       = useState("day");
  const [range, setRange]     = useState("720");
  const [start, setStart]     = useState("");
  const [end, setEnd]         = useState("");
  const [streamId, setStreamId] = useState("");
  const [weather, setWeather] = useState("");
  const [rows, setRows]       = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => { fetchCameras().then(r => setCameras(r.data)).catch(() => {}); }, []);

  const load = useCallback(() => {
    const params = { granularity: gran };
    if (streamId) params.stream_id = streamId;
    if (weather)  params.weather = weather;
    if (range === "custom") {
      if (start) params.start = new Date(start).toISOString();
      if (end)   params.end   = new Date(end).toISOString();
      if (!start && !end) params.hours = 720;
    } else {
      params.hours = Number(range);
    }
    setLoading(true);
    fetchReportSummary(params)
      .then(r => setRows(r.data.rows || []))
      .catch(() => setRows([]))
      .finally(() => setLoading(false));
  }, [gran, range, start, end, streamId, weather]);

  useEffect(() => {
    if (range === "custom") return;
    load();
  }, [gran, range, streamId, weather, load]);

  const totals = rows.reduce(
    (a, r) => ({ in: a.in + r.in, out: a.out + r.out, net: a.net + r.net }),
    { in: 0, out: 0, net: 0 }
  );

  const exportCsv = () => {
    const head = ["period", "in", "out", "net",
      ...CLASSES.flatMap(c => [`${c}_in`, `${c}_out`])];
    const lines = [head.join(",")];
    for (const r of rows) {
      lines.push([
        fmtPeriod(r.period, gran), r.in, r.out, r.net,
        ...CLASSES.flatMap(c => [cls(r, c, "in"), cls(r, c, "out")]),
      ].join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `report_${gran}_${streamId || "all"}_${weather || "all"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div style={s.page}>
      <PageHeader
        title="Reports"
        subtitle="IN / OUT / Net summary bucketed by day, week, month or year — broken down by class, per camera and weather."
        actions={
          <button style={s.exportBtn} onClick={exportCsv} disabled={!rows.length}>Export CSV</button>
        }
      />

      <div style={s.toolbar}>
        <span style={s.lbl}>Period</span>
        <select style={s.select} value={gran} onChange={e => setGran(e.target.value)}>
          {GRANS.map(g => <option key={g.value} value={g.value}>{g.label}</option>)}
        </select>

        <span style={s.lbl}>Range</span>
        <select style={s.select} value={range} onChange={e => setRange(e.target.value)}>
          {RANGES.map(r => <option key={r.value} value={r.value}>{r.label}</option>)}
        </select>
        {range === "custom" && (
          <>
            <input type="datetime-local" style={s.select} value={start} onChange={e => setStart(e.target.value)} />
            <input type="datetime-local" style={s.select} value={end} onChange={e => setEnd(e.target.value)} />
            <button style={s.applyBtn} onClick={load}>Apply</button>
          </>
        )}

        <span style={s.lbl}>Camera</span>
        <select style={s.select} value={streamId} onChange={e => setStreamId(e.target.value)}>
          <option value="">All</option>
          {cameras.map(c => <option key={c.id} value={c.name}>{c.name}</option>)}
        </select>

        <span style={s.lbl}>Weather</span>
        <select style={s.select} value={weather} onChange={e => setWeather(e.target.value)}>
          {WEATHERS.map(w => <option key={w || "all"} value={w}>{w || "All"}</option>)}
        </select>

        <div style={{ flex: 1 }} />
        <span style={s.count}>{loading ? "loading…" : `${rows.length} period${rows.length === 1 ? "" : "s"}`}</span>
      </div>

      <div className="card" style={s.tableCard}>
        <table style={s.table}>
          <thead>
            <tr>
              <th style={s.th}>Period</th>
              <th style={s.thNum}>IN</th>
              <th style={s.thNum}>OUT</th>
              <th style={s.thNum}>Net</th>
              {CLASSES.map(c => <th key={c} style={s.thNum}>{c} (in/out)</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} style={s.tr}>
                <td style={s.td}>{fmtPeriod(r.period, gran)}</td>
                <td style={{ ...s.tdNum, color: "var(--success)" }}>{r.in.toLocaleString()}</td>
                <td style={{ ...s.tdNum, color: "var(--danger)" }}>{r.out.toLocaleString()}</td>
                <td style={s.tdNum}>{r.net.toLocaleString()}</td>
                {CLASSES.map(c => (
                  <td key={c} style={s.tdNum}>
                    {cls(r, c, "in")} / {cls(r, c, "out")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {rows.length > 0 && (
            <tfoot>
              <tr>
                <td style={{ ...s.td, fontWeight: 700 }}>Total</td>
                <td style={{ ...s.tdNum, fontWeight: 700, color: "var(--success)" }}>{totals.in.toLocaleString()}</td>
                <td style={{ ...s.tdNum, fontWeight: 700, color: "var(--danger)" }}>{totals.out.toLocaleString()}</td>
                <td style={{ ...s.tdNum, fontWeight: 700 }}>{totals.net.toLocaleString()}</td>
                {CLASSES.map(c => <td key={c} style={s.tdNum} />)}
              </tr>
            </tfoot>
          )}
        </table>
        {!loading && rows.length === 0 && (
          <div style={s.empty}>No data for this range / camera / weather.</div>
        )}
      </div>
    </div>
  );
}

const s = {
  page:      { padding: 24, maxWidth: 1100, margin: "0 auto", display: "flex", flexDirection: "column", gap: 14 },
  toolbar:   { display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" },
  lbl:       { fontSize: 11, fontWeight: 600, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.07em", margin: "0 2px 0 8px" },
  select:    { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "5px 8px", color: "var(--text-pri)", fontSize: 12 },
  applyBtn:  { background: "var(--accent-soft)", border: "1px solid var(--accent)", borderRadius: 6, padding: "5px 12px", color: "var(--text-pri)", fontSize: 12, cursor: "pointer" },
  exportBtn: { background: "var(--accent)", color: "#fff", border: "none", borderRadius: 6, padding: "7px 14px", fontWeight: 700, fontSize: 12, cursor: "pointer" },
  count:     { fontSize: 11, color: "var(--text-muted)" },
  tableCard: { padding: 0, overflow: "auto" },
  table:     { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th:        { textAlign: "left", padding: "10px 12px", fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.05em", color: "var(--text-muted)", borderBottom: "1px solid var(--border)", position: "sticky", top: 0, background: "var(--bg-card)" },
  thNum:     { textAlign: "right", padding: "10px 12px", fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.05em", color: "var(--text-muted)", borderBottom: "1px solid var(--border)", position: "sticky", top: 0, background: "var(--bg-card)" },
  tr:        {},
  td:        { padding: "8px 12px", borderBottom: "1px solid var(--border)", color: "var(--text-pri)" },
  tdNum:     { padding: "8px 12px", borderBottom: "1px solid var(--border)", color: "var(--text-sec)", textAlign: "right", fontVariantNumeric: "tabular-nums" },
  empty:     { padding: "20px 12px", fontSize: 13, color: "var(--text-muted)", textAlign: "center" },
};
