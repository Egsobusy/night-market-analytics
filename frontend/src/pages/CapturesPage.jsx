import { useEffect, useRef, useState } from "react";
import { fetchSnapshots, fetchCameras, deleteSnapshot, clearSnapshots } from "../api/http";
import PageHeader from "../components/PageHeader";

const CLASS_META = {
  person:     { icon: "🚶", label: "Person" },
  motorcycle: { icon: "🏍", label: "Motorcycle" },
  car:        { icon: "🚗", label: "Car" },
};

const fmtTime = (t) =>
  new Date(t).toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });

function Pill({ active, onClick, children }) {
  return (
    <button style={{ ...s.pill, ...(active ? s.pillActive : {}) }} onClick={onClick}>
      {children}
    </button>
  );
}

/**
 * Proof gallery — annotated crops captured at the exact frame each crossing was
 * counted. New crossings arriving over the WebSocket prepend live.
 */
export default function CapturesPage({ wsMsg }) {
  const [cameras, setCameras] = useState([]);
  const [shots, setShots]     = useState([]);
  const [cam, setCam]         = useState("");
  const [cls, setCls]         = useState("");
  const [dir, setDir]         = useState("");
  const [zoom, setZoom]       = useState(null);   // image_path to enlarge
  const [loading, setLoading] = useState(true);
  const seen = useRef(new Set());

  useEffect(() => { fetchCameras().then(r => setCameras(r.data)).catch(() => {}); }, []);

  const load = () => {
    setLoading(true);
    const p = {};
    if (cam) p.stream_id = cam;
    if (cls) p.obj_class = cls;
    if (dir) p.direction = dir;
    fetchSnapshots({ ...p, limit: 200 })
      .then(r => {
        seen.current = new Set(r.data.map(x => x.image_path));
        setShots(r.data);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  };
  useEffect(load, [cam, cls, dir]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live prepend from WebSocket crossings that carry a snapshot
  useEffect(() => {
    if (!wsMsg || wsMsg.type !== "crossing") return;
    const d = wsMsg.data;
    if (!d.snapshot || seen.current.has(d.snapshot)) return;
    if (cam && d.stream_id !== cam) return;
    if (cls && (d.class || "person") !== cls) return;
    if (dir && d.direction !== dir) return;
    seen.current.add(d.snapshot);
    const shot = {
      id: `live-${d.snapshot}`,
      event_time: new Date().toISOString(),
      stream_id: d.stream_id, line_id: d.line_id,
      direction: d.direction, obj_class: d.class || "person",
      image_path: d.snapshot,
    };
    setShots(prev => [shot, ...prev].slice(0, 240));
  }, [wsMsg, cam, cls, dir]);

  // Delete one snapshot (id may be a real DB id or a "live-…" placeholder).
  const removeOne = async (shot, e) => {
    e.stopPropagation();
    setShots(prev => prev.filter(x => x.id !== shot.id));
    seen.current.delete(shot.image_path);
    if (typeof shot.id === "number") await deleteSnapshot(shot.id).catch(() => {});
  };

  // Clear everything currently filtered (camera/type/direction).
  const clearShown = async () => {
    const scope = [cam && `camera ${cam}`, cls, dir && dir.toUpperCase()].filter(Boolean).join(" · ") || "ALL cameras";
    if (!window.confirm(`Delete proof images for ${scope}? This cannot be undone.`)) return;
    const p = {};
    if (cam) p.stream_id = cam;
    if (cls) p.obj_class = cls;
    if (dir) p.direction = dir;
    await clearSnapshots(p).catch(() => {});
    seen.current = new Set();
    load();
  };

  return (
    <div style={s.page}>
      <PageHeader
        title="Proof Gallery"
        subtitle="Every counted crossing is captured at the exact frame — the object's box, the line it crossed, and IN/OUT. Newest first, live."
        actions={
          <>
            <span style={s.count}>{shots.length} captures</span>
            <button style={s.clearBtn} onClick={clearShown} disabled={shots.length === 0}>
              🗑 Clear{cam || cls || dir ? " shown" : " all"}
            </button>
          </>
        }
      />

      <div style={s.filters}>
        <span style={s.fLabel}>Camera</span>
        <Pill active={!cam} onClick={() => setCam("")}>All</Pill>
        {cameras.map(c => <Pill key={c.id} active={cam === c.name} onClick={() => setCam(c.name)}>{c.name}</Pill>)}
        <span style={{ ...s.fLabel, marginLeft: 14 }}>Type</span>
        <Pill active={!cls} onClick={() => setCls("")}>All</Pill>
        {Object.entries(CLASS_META).map(([id, m]) => (
          <Pill key={id} active={cls === id} onClick={() => setCls(id)}>{m.icon} {m.label}</Pill>
        ))}
        <span style={{ ...s.fLabel, marginLeft: 14 }}>Dir</span>
        <Pill active={!dir} onClick={() => setDir("")}>All</Pill>
        <Pill active={dir === "in"}  onClick={() => setDir("in")}>IN</Pill>
        <Pill active={dir === "out"} onClick={() => setDir("out")}>OUT</Pill>
      </div>

      {loading && shots.length === 0 && <div style={s.empty}>Loading…</div>}
      {!loading && shots.length === 0 && (
        <div style={s.empty}>
          No captures yet. As people and vehicles cross the lines, their proof images appear here.
        </div>
      )}

      <div style={s.grid}>
        {shots.map(shot => {
          const m = CLASS_META[shot.obj_class] || { icon: "•", label: shot.obj_class || "object" };
          const inDir = shot.direction === "in";
          return (
            <div key={shot.id} style={s.card} onClick={() => setZoom(shot.image_path)}>
              <div style={s.imgWrap}>
                <img src={`/captures/${shot.image_path}`} alt="crossing" style={s.img} loading="lazy" />
                <span style={{ ...s.dirBadge, background: inDir ? "var(--success)" : "var(--danger)" }}>
                  {inDir ? "IN" : "OUT"}
                </span>
                <button style={s.delBtn} title="Delete this proof" onClick={(e) => removeOne(shot, e)}>✕</button>
              </div>
              <div style={s.meta}>
                <span style={s.metaMain}>{m.icon} {m.label}</span>
                <span style={s.metaSub}>{shot.stream_id} · {shot.line_id}</span>
                <span style={s.metaTime}>{fmtTime(shot.event_time)}</span>
              </div>
            </div>
          );
        })}
      </div>

      {zoom && (
        <div style={s.lightbox} onClick={() => setZoom(null)}>
          <img src={`/captures/${zoom}`} alt="crossing" style={s.lightboxImg} />
        </div>
      )}
    </div>
  );
}

const s = {
  page:    { display: "flex", flexDirection: "column", height: "100%", padding: "16px 20px", overflow: "auto" },
  count:   { fontSize: 12, color: "var(--text-sec)", fontFamily: "var(--font-mono)" },
  clearBtn:{ background: "var(--danger-soft)", color: "var(--danger)", border: "1px solid var(--danger)", borderRadius: 6, padding: "5px 12px", fontSize: 12, fontWeight: 600, cursor: "pointer" },
  filters: { display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginBottom: 14, flexShrink: 0 },
  fLabel:  { fontSize: 11, fontWeight: 600, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.06em" },
  pill:    { background: "none", border: "1px solid var(--border)", borderRadius: 6, padding: "4px 11px", color: "var(--text-sec)", fontSize: 12, cursor: "pointer" },
  pillActive: { background: "var(--accent-soft)", border: "1px solid var(--accent)", color: "var(--text-pri)", fontWeight: 600 },
  empty:   { color: "var(--text-muted)", fontSize: 13, padding: "40px 0", textAlign: "center" },
  grid: {
    display: "grid", gap: 12,
    gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))",
  },
  card: {
    background: "var(--bg-card)", border: "1px solid var(--border)", borderRadius: "var(--radius)",
    overflow: "hidden", cursor: "pointer", boxShadow: "var(--shadow-card)",
    display: "flex", flexDirection: "column",
  },
  imgWrap: { position: "relative", background: "#000", aspectRatio: "1/1", overflow: "hidden" },
  img:     { width: "100%", height: "100%", objectFit: "contain", display: "block" },
  delBtn: {
    position: "absolute", top: 6, right: 6, width: 22, height: 22, borderRadius: "50%",
    border: "none", background: "rgba(0,0,0,0.6)", color: "#fff", fontSize: 12, lineHeight: 1,
    cursor: "pointer", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 2,
  },
  dirBadge: {
    position: "absolute", top: 6, left: 6, color: "#fff", fontSize: 10, fontWeight: 700,
    letterSpacing: "0.05em", padding: "1px 7px", borderRadius: 4,
  },
  meta:     { padding: "8px 10px", display: "flex", flexDirection: "column", gap: 2 },
  metaMain: { fontSize: 12.5, fontWeight: 600, color: "var(--text-pri)" },
  metaSub:  { fontSize: 11, color: "var(--text-sec)" },
  metaTime: { fontSize: 10.5, color: "var(--text-muted)", fontFamily: "var(--font-mono)" },
  lightbox: {
    position: "fixed", inset: 0, background: "rgba(0,0,0,0.85)", zIndex: 1000,
    display: "flex", alignItems: "center", justifyContent: "center", padding: 24, cursor: "zoom-out",
  },
  lightboxImg: { maxWidth: "90vw", maxHeight: "90vh", borderRadius: 8, boxShadow: "0 8px 40px rgba(0,0,0,0.6)" },
};
