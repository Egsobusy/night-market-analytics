import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { fetchCameras, fetchCameraLines, fetchTrafficSummary } from "../api/http";
import StreamPlayer from "../components/StreamPlayer";
import LineOverlay from "../components/LineOverlay";
import PageHeader from "../components/PageHeader";
import WeatherBadge from "../components/WeatherBadge";

const MAX_LOGS = 200;

// Object classes we count, with display metadata. Order = display order.
const CLASSES = [
  { id: "person",     label: "People",      icon: "🚶" },
  { id: "motorcycle", label: "Motorcycles", icon: "🏍" },
  { id: "car",        label: "Cars",        icon: "🚗" },
];

const emptyCounts = () => ({
  in: 0, out: 0,
  by_class: Object.fromEntries(CLASSES.map(c => [c.id, { in: 0, out: 0 }])),
});

// Add a single crossing into a counts object (mutates a fresh copy)
function addCrossing(counts, cls, dir) {
  const next = {
    in: counts.in + (dir === "in" ? 1 : 0),
    out: counts.out + (dir === "out" ? 1 : 0),
    by_class: { ...counts.by_class },
  };
  const c = next.by_class[cls] || { in: 0, out: 0 };
  next.by_class[cls] = {
    in: c.in + (dir === "in" ? 1 : 0),
    out: c.out + (dir === "out" ? 1 : 0),
  };
  return next;
}

// ── Live clock ─────────────────────────────────────────────────────────────────

function useNow(intervalMs = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

// Header clock — date + time
function Clock() {
  const now = useNow();
  return (
    <div style={s.clock}>
      <span style={s.clockDate}>
        {now.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}
      </span>
      <span style={s.clockTime}>{now.toLocaleTimeString("en-GB", { hour12: false })}</span>
    </div>
  );
}

// Small time badge burned over a camera video (top-right) — timestamps the feed
function ClockBadge() {
  const now = useNow();
  return (
    <span style={s.clockBadge}>
      {now.toLocaleTimeString("en-GB", { hour12: false })}
    </span>
  );
}

// ── Per-class chips (compact, used in tiles + detail) ──────────────────────────

function ClassChips({ counts, size = "sm" }) {
  const bc = counts?.by_class || {};
  const big = size === "lg";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: big ? 8 : 3 }}>
      {CLASSES.map(c => {
        const v = bc[c.id] || { in: 0, out: 0 };
        return (
          <div key={c.id} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: big ? 13 : 11 }}>
            <span style={{ width: big ? 18 : 14 }}>{c.icon}</span>
            {big && <span style={{ flex: 1, color: "var(--text-sec)" }}>{c.label}</span>}
            <span style={{ color: "var(--success)", fontFamily: "var(--font-mono)" }}>↓{v.in}</span>
            <span style={{ color: "var(--danger)",  fontFamily: "var(--font-mono)" }}>↑{v.out}</span>
          </div>
        );
      })}
    </div>
  );
}

// ── CameraTile ────────────────────────────────────────────────────────────────

function CameraTile({ camera, counts, lines, lineCounts, onClick }) {
  const [hover, setHover] = useState(false);
  const n = counts || emptyCounts();

  return (
    <div
      style={{ ...s.tile, border: `1px solid ${hover ? "var(--accent)" : "var(--border)"}` }}
      onClick={onClick}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
    >
      <StreamPlayer
        name={camera.name}
        style={s.tileVideo}
        objectFit="fill"
        overlay={<><LineOverlay lines={lines} camId={camera.name} counts={lineCounts} /><ClockBadge /></>}
      />
      <div style={s.tileBar}>
        <span style={s.tileName}>{camera.name}</span>
        <ClassChips counts={n} />
      </div>
    </div>
  );
}

// ── StatCard + EventLog ───────────────────────────────────────────────────────

function KPI({ label, value, color }) {
  return (
    <div style={s.kpi}>
      <span style={s.kpiLabel}>{label}</span>
      <span style={{ ...s.kpiValue, color }}>{value}</span>
    </div>
  );
}

function StatCard({ label, value, color }) {
  return (
    <div className="card" style={s.stat}>
      <div style={s.statLabel}>{label}</div>
      <div style={{ ...s.statVal, color: color || "var(--text-pri)" }}>{value}</div>
    </div>
  );
}

function EventColumn({ title, color, accent, logs }) {
  const endRef = useRef(null);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [logs]);
  return (
    <div style={s.logCol}>
      <div style={{ ...s.logHeader, color }}>
        <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <span style={{ ...s.logDot, background: color }} /> {title}
        </span>
        <span style={{ fontWeight: 700, color }}>{logs.length}</span>
      </div>
      <div style={s.logBody}>
        {logs.length === 0 && <div style={s.logEmpty}>None yet…</div>}
        {logs.map((e, i) => (
          <div key={i} style={s.logRow}>
            <span style={s.logTime}>{e.time}</span>
            <span style={{ color: "var(--text-sec)", fontSize: 11 }}>
              {CLASSES.find(c => c.id === e.cls)?.icon || ""} {e.line} · <strong style={{ color: "var(--text-pri)" }}>{e.src}</strong>
            </span>
          </div>
        ))}
        <div ref={endRef} />
      </div>
    </div>
  );
}

function EventLog({ logs }) {
  const inLogs  = logs.filter(e => e.direction === "in");
  const outLogs = logs.filter(e => e.direction === "out");
  return (
    <div style={s.log}>
      <EventColumn title="IN"  color="var(--success)" logs={inLogs} />
      <div style={s.logDivider} />
      <EventColumn title="OUT" color="var(--danger)" logs={outLogs} />
    </div>
  );
}

// ── Main ──────────────────────────────────────────────────────────────────────

export default function LiveDashboard({ wsMsg }) {
  const [cameras, setCameras]   = useState([]);
  const [camLines, setCamLines] = useState({});   // { camName: [lines] }
  const [selected, setSelected] = useState(null);
  const [logs, setLogs]         = useState([]);
  const [perCam, setPerCam]     = useState({});
  const [perLine, setPerLine]   = useState({});   // { "cam:line": {in, out} }
  // Demo test session — a zeroed board that counts live from the moment it starts
  const [test, setTest]         = useState({ active: false, cam: null, since: 0, counts: emptyCounts(), logs: [] });
  const testRef = useRef(test);    testRef.current = test;
  const selectedRef = useRef(selected); selectedRef.current = selected;

  // Load cameras + their lines; seed today's totals from the database so the
  // counters survive page reloads instead of starting at zero.
  useEffect(() => {
    fetchCameras().then(r => {
      setCameras(r.data);
      r.data.forEach(cam => {
        fetchCameraLines(cam.id)
          .then(lr => setCamLines(prev => ({ ...prev, [cam.name]: lr.data })))
          .catch(() => {});
      });
    }).catch(() => {});
    fetchTrafficSummary({ hours: 24 }).then(r => {
      const seeded = {};
      r.data.forEach(row => {
        const base = emptyCounts();
        base.in = row.in; base.out = row.out;
        Object.entries(row.by_class || {}).forEach(([cls, v]) => {
          base.by_class[cls] = { in: v.in, out: v.out };
        });
        seeded[row.stream_id] = base;
      });
      setPerCam(seeded);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (!wsMsg || wsMsg.type !== "crossing") return;
    const d = wsMsg.data;
    const cls = d.class || "person";
    const ts = new Date().toLocaleTimeString("en-US", { hour12: false });
    const entry = { time: ts, direction: d.direction, line: d.line_id, src: d.stream_id, cls };
    setLogs(prev => { const next = [...prev, entry]; return next.length > MAX_LOGS ? next.slice(-MAX_LOGS) : next; });
    setPerCam(prev => ({
      ...prev,
      [d.stream_id]: addCrossing(prev[d.stream_id] || emptyCounts(), cls, d.direction),
    }));
    setPerLine(prev => {
      const key = `${d.stream_id}:${d.line_id}`;
      return { ...prev, [key]: addCrossing(prev[key] || emptyCounts(), cls, d.direction) };
    });
    // Demo test session — accumulate only for the camera under test, live
    const t = testRef.current;
    if (t.active && t.cam === d.stream_id) {
      setTest(prev => ({
        ...prev,
        counts: addCrossing(prev.counts, cls, d.direction),
        logs: [...prev.logs, entry].slice(-MAX_LOGS),
      }));
    }
  }, [wsMsg]);

  const startTest = (camName) =>
    setTest({ active: true, cam: camName, since: Date.now(), counts: emptyCounts(), logs: [] });
  const stopTest = () => setTest(t => ({ ...t, active: false }));

  // {line_id: {in, out}} for one camera — feeds the per-line overlay labels
  const lineCountsFor = (camName) => {
    const out = {};
    Object.entries(perLine).forEach(([key, val]) => {
      if (key.startsWith(`${camName}:`)) out[key.slice(camName.length + 1)] = val;
    });
    return out;
  };

  const totalIn  = Object.values(perCam).reduce((a, c) => a + c.in,  0);
  const totalOut = Object.values(perCam).reduce((a, c) => a + c.out, 0);

  // Built as plain elements (not nested components) so that frequent re-renders
  // from crossing events reconcile the header instead of remounting it — a fresh
  // component type each render would unmount/remount WeatherBadge and the Clock,
  // making the weather chip flicker on and off.
  const totals = (
    <div style={s.totalRow}>
      <KPI label="In today"  value={totalIn}             color="var(--success)" />
      <KPI label="Out today" value={totalOut}            color="var(--danger)"  />
      <KPI label="Net"       value={totalIn - totalOut}  color="var(--accent)"  />
    </div>
  );

  const header = (
    <PageHeader
      title="Live Cameras"
      subtitle="Real-time monitoring with person detection and line-crossing counts. Click a camera to expand."
      actions={<><WeatherBadge />{totals}<Clock /></>}
    />
  );

  if (cameras.length === 0) {
    return (
      <div style={s.page}>
        {header}
        <div style={s.empty}>
          <svg width="40" height="40" viewBox="0 0 40 40" fill="none">
            <rect x="3" y="8" width="26" height="20" rx="3" stroke="var(--text-muted)" strokeWidth="1.5" />
            <polyline points="29,16 37,12 37,28 29,24" stroke="var(--text-muted)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <div style={s.emptyTitle}>No cameras configured</div>
          <div style={s.emptySub}>Go to <strong>Management → Cameras</strong> to add your first camera.</div>
        </div>
      </div>
    );
  }

  // ── Detail view ─────────────────────────────────────────────────────────────
  if (selected) {
    // In test mode the board is the live zeroed session; otherwise today's totals.
    const testing  = test.active && test.cam === selected.name;
    const board    = testing ? test.counts : (perCam[selected.name] || emptyCounts());
    const boardLogs = testing ? test.logs : logs.filter(l => l.src === selected.name);
    return (
      <div style={{ ...s.page, overflow: "hidden" }}>
        <div style={s.detailHeader}>
          <button style={s.backBtn} onClick={() => setSelected(null)}>← All Cameras</button>
          <div style={s.detailTitle}>{selected.name}</div>
          {/* Camera quick-switch pills */}
          <div style={s.camPills}>
            {cameras.map(c => (
              <button
                key={c.id}
                style={{ ...s.pill, ...(c.id === selected.id ? s.pillActive : {}) }}
                onClick={() => setSelected(c)}
              >
                {c.name}
              </button>
            ))}
          </div>
          <div style={{ flex: 1 }} />
          {testing ? (
            <button style={{ ...s.backBtn, ...s.testStop }} onClick={stopTest}>■ Stop Test</button>
          ) : (
            <button style={{ ...s.backBtn, ...s.testStart }} onClick={() => startTest(selected.name)}>▶ Test</button>
          )}
          <Clock />
          <Link to="/safety" style={s.backBtn}>Heatmap →</Link>
        </div>
        <div style={s.detailContent}>
          <StreamPlayer
            name={selected.name}
            style={s.detailVideo}
            objectFit="fill"
            overlay={
              <>
                <LineOverlay
                  lines={camLines[selected.name] || []}
                  camId={selected.name}
                  counts={lineCountsFor(selected.name)}
                />
                <ClockBadge />
              </>
            }
          />
          <div style={s.detailSide}>
            {testing && (
              <div style={s.testBanner}>
                <span><strong>DEMO TEST</strong> · counting from zero</span>
                <span style={s.testSince}>started {new Date(test.since).toLocaleTimeString("en-GB", { hour12: false })}</span>
              </div>
            )}
            <div style={s.statRow}>
              <StatCard label="IN"  value={board.in}              color="var(--success)" />
              <StatCard label="OUT" value={board.out}             color="var(--danger)"  />
              <StatCard label="Net" value={board.in - board.out}  color="var(--accent)"  />
            </div>
            <div className="card" style={s.byClassCard}>
              <div style={s.byClassTitle}>By type · ↓ in  ↑ out</div>
              <ClassChips counts={board} size="lg" />
            </div>
            <EventLog logs={boardLogs} />
          </div>
        </div>
      </div>
    );
  }

  // ── Camera grid ─────────────────────────────────────────────────────────────
  const cols = cameras.length <= 2 ? cameras.length : 2;
  return (
    <div style={s.page}>
      {header}
      <div style={{ ...s.grid, gridTemplateColumns: `repeat(${cols}, 1fr)` }}>
        {cameras.map(cam => (
          <CameraTile
            key={cam.id}
            camera={cam}
            counts={perCam[cam.name]}
            lines={camLines[cam.name] || []}
            lineCounts={lineCountsFor(cam.name)}
            onClick={() => setSelected(cam)}
          />
        ))}
      </div>
    </div>
  );
}

// ── Styles ────────────────────────────────────────────────────────────────────

const s = {
  page: { display: "flex", flexDirection: "column", height: "100%", padding: "16px 20px", gap: 12, overflow: "auto" },

  totalRow: { display: "flex", gap: 10 },
  kpi: {
    display: "flex", flexDirection: "column", alignItems: "center", gap: 1,
    background: "var(--bg-card)", border: "1px solid var(--border)",
    borderRadius: "var(--radius-sm)", padding: "6px 16px", minWidth: 86,
  },
  kpiLabel: { fontSize: 10, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-muted)" },
  kpiValue: { fontSize: 18, fontWeight: 700, fontFamily: "var(--font-mono)", lineHeight: 1.2 },

  grid: { display: "grid", gap: 12, flex: 1, alignContent: "start", gridAutoRows: "min-content" },
  tile: {
    background: "var(--bg-card)", borderRadius: "var(--radius)",
    overflow: "hidden", cursor: "pointer", transition: "border-color 0.15s",
    display: "flex", flexDirection: "column", boxShadow: "var(--shadow-card)",
  },
  // 1920/1088 matches the muxer output exactly so the SVG line overlay
  // (normalised coords × container size) aligns with the video content.
  tileVideo: { width: "100%", aspectRatio: "1920/1088", flexShrink: 0 },
  tileBar: {
    display: "flex", alignItems: "center", justifyContent: "space-between",
    padding: "8px 12px", background: "var(--bg-surface)", flexShrink: 0,
  },
  tileName:   { fontSize: 13, fontWeight: 600, color: "var(--text-pri)" },
  tileCounts: { display: "flex", gap: 10 },
  byClassCard: { padding: "12px 14px", flexShrink: 0 },
  byClassTitle: { fontSize: 10, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-muted)", marginBottom: 10 },

  empty:      { flex: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 10 },
  emptyTitle: { fontSize: 16, fontWeight: 600, color: "var(--text-sec)" },
  emptySub:   { fontSize: 13, color: "var(--text-muted)", textAlign: "center" },

  detailHeader: { display: "flex", alignItems: "center", gap: 10, flexShrink: 0, flexWrap: "wrap" },
  backBtn: {
    background: "none", border: "1px solid var(--border)", borderRadius: 6,
    padding: "5px 12px", color: "var(--text-sec)", fontSize: 12, cursor: "pointer", flexShrink: 0,
  },
  detailTitle: { fontSize: 15, fontWeight: 700, color: "var(--text-pri)", flexShrink: 0 },
  camPills: { display: "flex", gap: 4, flexWrap: "wrap" },
  pill: {
    background: "none", border: "1px solid var(--border)", borderRadius: 5,
    padding: "3px 10px", color: "var(--text-muted)", fontSize: 11, cursor: "pointer",
  },
  pillActive: { background: "var(--accent-soft)", border: "1px solid var(--accent)", color: "var(--text-pri)" },
  detailContent: { display: "flex", gap: 12, flex: 1, minHeight: 0 },
  detailVideo: { flex: "0 0 68%", aspectRatio: "1920/1088", alignSelf: "flex-start", borderRadius: 8, overflow: "hidden", minWidth: 0, maxHeight: "100%" },
  detailSide: { flex: 1, display: "flex", flexDirection: "column", gap: 10, minWidth: 0, overflow: "hidden" },

  statRow:  { display: "flex", gap: 8, flexShrink: 0 },
  stat:     { flex: 1, textAlign: "center", padding: "10px 0" },
  statLabel:{ fontSize: 10, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-muted)", marginBottom: 4 },
  statVal:  { fontSize: 28, fontWeight: 700, fontFamily: "var(--font-mono)" },

  // Event log: two side-by-side columns, IN | OUT
  log:        { flex: 1, display: "flex", flexDirection: "row", background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: 8, overflow: "hidden", minHeight: 0 },
  logCol:     { flex: 1, display: "flex", flexDirection: "column", minWidth: 0, minHeight: 0 },
  logDivider: { width: 1, background: "var(--border)", flexShrink: 0 },
  logHeader:  { display: "flex", justifyContent: "space-between", alignItems: "center", padding: "8px 10px", borderBottom: "1px solid var(--border)", fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.07em", flexShrink: 0 },
  logDot:     { width: 7, height: 7, borderRadius: "50%", display: "inline-block" },
  logBody:    { flex: 1, overflowY: "auto", padding: "4px 0", fontFamily: "var(--font-mono)", fontSize: 11, minHeight: 0 },
  logEmpty:   { color: "var(--text-muted)", padding: "16px 10px" },
  logRow:     { display: "flex", alignItems: "center", gap: 8, padding: "2px 10px" },
  logTime:    { color: "var(--text-muted)", minWidth: 60, flexShrink: 0 },

  // Clocks
  clock:      { display: "flex", flexDirection: "column", alignItems: "flex-end", lineHeight: 1.15, marginLeft: 4 },
  clockDate:  { fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.05em" },
  clockTime:  { fontSize: 18, fontWeight: 700, fontFamily: "var(--font-mono)", color: "var(--text-pri)", fontVariantNumeric: "tabular-nums" },
  clockBadge: {
    position: "absolute", top: 8, right: 8, zIndex: 2,
    background: "rgba(0,0,0,0.6)", borderRadius: 4, padding: "2px 7px",
    fontSize: 11, fontWeight: 600, fontFamily: "var(--font-mono)", color: "#fff",
    fontVariantNumeric: "tabular-nums", letterSpacing: "0.03em",
  },

  // Demo test
  testStart: { borderColor: "var(--accent)", color: "var(--accent)", fontWeight: 600 },
  testStop:  { borderColor: "var(--warning)", color: "var(--warning)", fontWeight: 600, background: "var(--warning-soft)" },
  testBanner: {
    display: "flex", justifyContent: "space-between", alignItems: "center",
    background: "var(--warning-soft)", border: "1px solid var(--warning)",
    borderRadius: "var(--radius-sm)", padding: "7px 12px", fontSize: 12,
    color: "var(--warning)", flexShrink: 0,
  },
  testSince: { fontSize: 11, fontFamily: "var(--font-mono)", opacity: 0.85 },
};
