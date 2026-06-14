import { useEffect, useState } from "react";
import { eraseData, fetchCameras, fetchTrafficSummary } from "../api/http";
import PageHeader from "../components/PageHeader";

const TARGETS = [
  { value: "all",          label: "Everything (tracking + crossings + demographics)" },
  { value: "tracking",     label: "Tracking events (positions, dwell)" },
  { value: "zones",        label: "Line crossings (IN/OUT counts)" },
  { value: "demographics", label: "Demographics (age / gender)" },
];

export default function DataPage() {
  const [cameras, setCameras] = useState([]);
  const [summary, setSummary] = useState([]);
  const [target, setTarget]   = useState("all");
  const [mode, setMode]       = useState("all");      // all | before | range
  const [before, setBefore]   = useState("");
  const [start, setStart]     = useState("");
  const [end, setEnd]         = useState("");
  const [streamId, setStreamId] = useState("");
  const [weather, setWeather] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy]       = useState(false);
  const [result, setResult]   = useState(null);
  const [error, setError]     = useState("");

  const refresh = () => {
    fetchCameras().then(r => setCameras(r.data)).catch(() => {});
    const p = { hours: 24 * 365 };
    if (weather) p.weather = weather;
    fetchTrafficSummary(p).then(r => setSummary(r.data)).catch(() => {});
  };
  useEffect(refresh, [weather]);

  const buildParams = () => {
    const p = { target };
    if (mode === "before" && before) p.end = new Date(before).toISOString();
    if (mode === "range") {
      if (start) p.start = new Date(start).toISOString();
      if (end)   p.end   = new Date(end).toISOString();
    }
    if (streamId) p.stream_id = streamId;
    if (weather)  p.weather   = weather;
    return p;
  };

  const doErase = async () => {
    setBusy(true); setError(""); setResult(null);
    try {
      const r = await eraseData(buildParams());
      setResult(r.data);
      refresh();
    } catch (e) {
      setError(e.response?.data?.detail || "Erase failed.");
    } finally {
      setBusy(false);
      setConfirming(false);
    }
  };

  return (
    <div style={s.page}>
      <PageHeader
        title="Data Management"
        subtitle="Erase recorded analytics data. Camera configuration and counting lines are never deleted here."
      />

      <div style={s.row}>
        <div className="card" style={s.formCard}>
          <div style={s.sectionTitle}>Erase data</div>

          <label style={s.label}>
            What to erase
            <select style={s.select} value={target} onChange={e => setTarget(e.target.value)}>
              {TARGETS.map(t => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </label>

          <label style={s.label}>
            Time filter
            <select style={s.select} value={mode} onChange={e => setMode(e.target.value)}>
              <option value="all">All time</option>
              <option value="before">Older than a date</option>
              <option value="range">Specific time range</option>
            </select>
          </label>

          {mode === "before" && (
            <label style={s.label}>
              Delete everything before
              <input type="datetime-local" style={s.input} value={before} onChange={e => setBefore(e.target.value)} />
            </label>
          )}
          {mode === "range" && (
            <div style={{ display: "flex", gap: 12 }}>
              <label style={{ ...s.label, flex: 1 }}>
                From
                <input type="datetime-local" style={s.input} value={start} onChange={e => setStart(e.target.value)} />
              </label>
              <label style={{ ...s.label, flex: 1 }}>
                To
                <input type="datetime-local" style={s.input} value={end} onChange={e => setEnd(e.target.value)} />
              </label>
            </div>
          )}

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
              <option value="">All weather</option>
              {["Clear", "Cloudy", "Rain", "Storm"].map(w => <option key={w} value={w}>{w}</option>)}
            </select>
          </label>

          {error && <div style={s.error}>{error}</div>}
          {result && (
            <div style={s.success}>
              Deleted {Object.entries(result.deleted).map(([k, v]) => `${v} ${k}`).join(", ")} rows.
            </div>
          )}

          {!confirming ? (
            <button style={s.btnDanger} onClick={() => setConfirming(true)} disabled={busy}>
              Erase data…
            </button>
          ) : (
            <div style={s.confirmRow}>
              <span style={{ fontSize: 12, color: "var(--danger)", fontWeight: 600 }}>
                This cannot be undone. Are you sure?
              </span>
              <button style={s.btnDanger} onClick={doErase} disabled={busy}>
                {busy ? "Erasing…" : "Yes, erase"}
              </button>
              <button style={s.btnSm} onClick={() => setConfirming(false)} disabled={busy}>
                Cancel
              </button>
            </div>
          )}
        </div>

        <div className="card" style={s.summaryCard}>
          <div style={s.sectionTitle}>Stored crossings per camera (all time)</div>
          {summary.length === 0 && (
            <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "12px 0" }}>
              No crossing data stored.
            </div>
          )}
          {summary.map(row => (
            <div key={row.stream_id} style={s.summaryRow}>
              <span style={{ fontWeight: 600, color: "var(--text-pri)" }}>{row.stream_id}</span>
              <span>
                <span style={{ color: "var(--success)" }}>IN {row.in}</span>
                {" · "}
                <span style={{ color: "var(--danger)" }}>OUT {row.out}</span>
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

const s = {
  page:        { padding: 24, maxWidth: 980, margin: "0 auto" },
  heading:     { fontSize: 20, fontWeight: 700, marginBottom: 4, color: "var(--text-pri)" },
  note:        { fontSize: 12, color: "var(--text-muted)", marginBottom: 20 },
  row:         { display: "flex", gap: 16, alignItems: "flex-start", flexWrap: "wrap" },
  formCard:    { flex: "1 1 380px", display: "flex", flexDirection: "column", gap: 14, padding: 18 },
  summaryCard: { flex: "1 1 300px", padding: 18 },
  sectionTitle:{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-sec)", marginBottom: 4 },
  label:       { display: "flex", flexDirection: "column", gap: 5, fontSize: 11, fontWeight: 600, color: "var(--text-sec)", textTransform: "uppercase", letterSpacing: "0.06em" },
  select:      { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "7px 9px", color: "var(--text-pri)", fontSize: 13 },
  input:       { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "7px 9px", color: "var(--text-pri)", fontSize: 13 },
  btnDanger:   { background: "var(--danger-soft)", color: "var(--danger)", border: "1px solid var(--danger)", borderRadius: 6, padding: "9px 18px", fontWeight: 700, fontSize: 13, cursor: "pointer", alignSelf: "flex-start" },
  btnSm:       { background: "var(--bg-surface)", color: "var(--text-sec)", border: "1px solid var(--border)", borderRadius: 6, padding: "8px 14px", fontSize: 12, cursor: "pointer" },
  confirmRow:  { display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" },
  error:       { color: "var(--danger)", fontSize: 12, padding: "8px 12px", background: "var(--danger-soft)", borderRadius: 6 },
  success:     { color: "var(--success)", fontSize: 12, padding: "8px 12px", background: "var(--success-soft)", borderRadius: 6 },
  summaryRow:  { display: "flex", justifyContent: "space-between", padding: "7px 0", borderBottom: "1px solid var(--border)", fontSize: 13 },
};
