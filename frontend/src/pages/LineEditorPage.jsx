import { useEffect, useRef, useState, useCallback } from "react";
import { fetchCameras, fetchCameraLines, saveCameraLines } from "../api/http";
import StreamPlayer from "../components/StreamPlayer";
import PageHeader from "../components/PageHeader";

export default function LineEditorPage() {
  const [cameras, setCameras]   = useState([]);
  const [selCamId, setSelCamId] = useState(null);
  const [selCamName, setSelCamName] = useState("");
  const [lines, setLines]       = useState([]);
  const [history, setHistory]   = useState([]);   // undo stack of lines snapshots
  const [pending, setPending]   = useState(null);
  const [saved, setSaved]       = useState(false);
  const [error, setError]       = useState("");
  const canvasRef   = useRef(null);
  const editStartRef = useRef(null);  // snapshot when a rename starts

  const pushHistory = useCallback((snapshot) => {
    setHistory(prev => [...prev.slice(-30), snapshot]);
  }, []);

  const undo = useCallback(() => {
    if (history.length === 0) return;
    setLines(history[history.length - 1]);
    setHistory(prev => prev.slice(0, -1));
    setPending(null);
  }, [history]);

  // Ctrl+Z undo
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "z") { e.preventDefault(); undo(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undo]);

  useEffect(() => {
    fetchCameras().then(r => {
      setCameras(r.data);
      if (r.data.length > 0) {
        setSelCamId(r.data[0].id);
        setSelCamName(r.data[0].name);
      }
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (!selCamId) return;
    fetchCameraLines(selCamId).then(r => { setLines(r.data); setHistory([]); }).catch(() => setLines([]));
    setPending(null);
  }, [selCamId]);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);

    // Grid
    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    ctx.lineWidth = 1;
    for (let i = 1; i < 10; i++) {
      ctx.beginPath(); ctx.moveTo(i * W / 10, 0); ctx.lineTo(i * W / 10, H); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(0, i * H / 10); ctx.lineTo(W, i * H / 10); ctx.stroke();
    }

    lines.forEach((l) => {
      const x1 = l.x1 * W, y1 = l.y1 * H, x2 = l.x2 * W, y2 = l.y2 * H;
      ctx.strokeStyle = "#4f8ef7";
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
      _drawArrow(ctx, x1, y1, x2, y2, "#4f8ef7");
      ctx.fillStyle = "#4f8ef7";
      ctx.font = "12px monospace";
      ctx.fillText(l.line_id, (x1 + x2) / 2 + 4, (y1 + y2) / 2 - 4);

      // IN-direction tick: the normal (-dy, dx) points to the side that counts
      // as IN (same convention as the edge analytics + OSD overlay).
      const dx = x2 - x1, dy = y2 - y1;
      const len = Math.max(Math.hypot(dx, dy), 1e-6);
      const nx = -dy / len, ny = dx / len;
      const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
      const tx = mx + nx * 34, ty = my + ny * 34;
      ctx.strokeStyle = "#38a169";
      ctx.beginPath(); ctx.moveTo(mx, my); ctx.lineTo(tx, ty); ctx.stroke();
      _drawArrow(ctx, mx, my, tx, ty, "#38a169");
      ctx.fillStyle = "#38a169";
      ctx.font = "bold 11px monospace";
      ctx.fillText("IN", tx + nx * 12 - 7, ty + ny * 12 + 4);
    });

    if (pending) {
      const px = pending.x * W, py = pending.y * H;
      ctx.fillStyle = "#f6ad55";
      ctx.beginPath(); ctx.arc(px, py, 5, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "#f6ad55";
      ctx.font = "11px monospace";
      ctx.fillText("P1 — click P2", px + 8, py - 6);
    }
  }, [lines, pending]);

  useEffect(() => { draw(); }, [draw]);

  const handleCanvasClick = useCallback((e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width;
    const y = (e.clientY - rect.top)  / rect.height;

    if (!pending) {
      setPending({ x, y });
    } else if (Math.hypot(x - pending.x, y - pending.y) < 0.02) {
      // Zero-length lines can never be crossed — treat the second click as a cancel.
      setPending(null);
    } else {
      const newLine = {
        line_id: `line-${lines.length + 1}`,
        x1: pending.x, y1: pending.y,
        x2: x,         y2: y,
      };
      pushHistory(lines);
      setLines(prev => [...prev, newLine]);
      setPending(null);
    }
  }, [pending, lines, pushHistory]);

  const deleteLine = (idx) => {
    pushHistory(lines);
    setLines(prev => prev.filter((_, i) => i !== idx));
  };

  const updateLineId = (idx, val) =>
    setLines(prev => prev.map((l, i) => i === idx ? { ...l, line_id: val } : l));

  const handleSave = async () => {
    setError(""); setSaved(false);
    try {
      await saveCameraLines(selCamId, lines);
      setSaved(true);
      setHistory([]);
      setTimeout(() => setSaved(false), 2500);
    } catch (e) {
      setError(e.response?.data?.detail || "Save failed.");
    }
  };

  const selCam = cameras.find(c => c.id === selCamId);

  return (
    <div style={s.page}>
      <PageHeader
        title="Line Editor"
        subtitle={<>Click two points to draw a directed counting line (P1→P2). The green <strong style={{ color: "var(--success)" }}>IN</strong> arrow
          shows which crossing direction counts as IN — redraw the other way to flip it.
          Ctrl+Z to undo. Saved lines reach the cameras within 5 seconds.</>}
      />

      <div style={s.row}>
        {/* Canvas */}
        <div style={s.canvasWrap} className="card">
          <div style={s.camBar}>
            <select
              value={selCamId || ""}
              onChange={e => {
                const id = parseInt(e.target.value);
                setSelCamId(id);
                setSelCamName(cameras.find(c => c.id === id)?.name || "");
              }}
              style={s.select}
            >
              {cameras.map(c => <option key={c.id} value={c.id}>{c.name} ({c.type})</option>)}
            </select>
            <span style={s.hint}>
              {pending ? "Click to place P2" : "Click to start a new line"}
            </span>
          </div>

          <div style={s.videoWrap}>
            {selCam && <VideoBackground name={selCam.name} />}
            <canvas
              ref={canvasRef}
              width={960}
              height={540}
              style={s.canvas}
              onClick={handleCanvasClick}
            />
          </div>
        </div>

        {/* Sidebar: line list + actions */}
        <div style={s.sidebar}>
          <div className="card" style={s.listCard}>
            <div style={s.listHeader}>
              <span>Lines <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>({lines.length})</span></span>
            </div>

            {lines.length === 0 && (
              <div style={{ padding: "14px 16px", color: "var(--text-muted)", fontSize: 12 }}>
                No lines yet. Click on the canvas to add one.
              </div>
            )}

            {lines.map((l, i) => (
              <LineRow
                key={i}
                line={l}
                onRenameStart={() => { editStartRef.current = lines; }}
                onRenameCommit={(val) => {
                  if (editStartRef.current && editStartRef.current[i]?.line_id !== val) {
                    pushHistory(editStartRef.current);
                  }
                  editStartRef.current = null;
                }}
                onChange={(val) => updateLineId(i, val)}
                onDelete={() => deleteLine(i)}
              />
            ))}
          </div>

          <div style={s.actionRow}>
            <button
              style={{ ...s.btnSm, opacity: history.length === 0 ? 0.4 : 1 }}
              onClick={undo}
              disabled={history.length === 0}
              title="Ctrl+Z"
            >
              ↩ Undo
            </button>
            {pending && (
              <button style={s.btnSm} onClick={() => setPending(null)}>
                ✕ Cancel
              </button>
            )}
          </div>

          {error && <div style={s.error}>{error}</div>}
          {saved && <div style={s.success}>Saved — edge will reload within 5 s.</div>}

          <button style={s.btnPrimary} onClick={handleSave} disabled={!selCamId}>
            Save Lines
          </button>
        </div>
      </div>
    </div>
  );
}

function LineRow({ line, onRenameStart, onRenameCommit, onChange, onDelete }) {
  return (
    <div style={s.lineRow}>
      <div style={{ flex: 1, minWidth: 0 }}>
        <input
          style={s.lineIdInput}
          value={line.line_id}
          onFocus={onRenameStart}
          onBlur={(e) => onRenameCommit(e.target.value)}
          onChange={(e) => onChange(e.target.value)}
        />
        <div style={s.coords}>
          ({line.x1.toFixed(2)},{line.y1.toFixed(2)}) → ({line.x2.toFixed(2)},{line.y2.toFixed(2)})
        </div>
      </div>
      <button style={s.delBtn} onClick={onDelete} title="Delete line">
        🗑 Delete
      </button>
    </div>
  );
}

function VideoBackground({ name }) {
  return (
    <div style={{ position: "absolute", inset: 0, opacity: 0.55 }}>
      <StreamPlayer name={name} style={{ width: "100%", height: "100%" }} objectFit="fill" />
    </div>
  );
}

function _drawArrow(ctx, x1, y1, x2, y2, color) {
  const angle = Math.atan2(y2 - y1, x2 - x1);
  const len = 12, spread = Math.PI / 6;
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(x2, y2);
  ctx.lineTo(x2 - len * Math.cos(angle - spread), y2 - len * Math.sin(angle - spread));
  ctx.moveTo(x2, y2);
  ctx.lineTo(x2 - len * Math.cos(angle + spread), y2 - len * Math.sin(angle + spread));
  ctx.stroke();
}

const s = {
  page:       { padding: 24, maxWidth: 1200, margin: "0 auto" },
  heading:    { fontSize: 20, fontWeight: 700, marginBottom: 4, color: "var(--text-pri)" },
  note:       { fontSize: 12, color: "var(--text-muted)", marginBottom: 20 },
  row:        { display: "flex", gap: 16, alignItems: "flex-start" },
  canvasWrap: { flex: 1, padding: 0, overflow: "hidden" },
  camBar:     { display: "flex", alignItems: "center", gap: 12, padding: "10px 14px", borderBottom: "1px solid var(--border)" },
  select:     { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "5px 8px", color: "var(--text-pri)", fontSize: 12 },
  hint:       { fontSize: 11, color: "var(--text-muted)" },
  // 1088/1920 = 56.667% — matches the muxer output so canvas coords map 1:1 onto the video
  videoWrap:  { position: "relative", width: "100%", paddingBottom: "56.6667%", background: "#0a0a0a" },
  canvas:     { position: "absolute", inset: 0, width: "100%", height: "100%", cursor: "crosshair" },
  sidebar:    { width: 280, flexShrink: 0, display: "flex", flexDirection: "column", gap: 10 },
  listCard:   { padding: 0, overflow: "hidden" },
  listHeader: { display: "flex", justifyContent: "space-between", alignItems: "center", padding: "10px 16px", borderBottom: "1px solid var(--border)", fontSize: 11, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--text-sec)" },
  lineRow:    { display: "flex", alignItems: "center", gap: 8, padding: "8px 12px", borderBottom: "1px solid var(--border)" },
  lineIdInput:{ width: "100%", background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 4, padding: "3px 6px", color: "var(--text-pri)", fontSize: 12, fontFamily: "var(--font-mono)", marginBottom: 2 },
  coords:     { fontSize: 10, color: "var(--text-muted)", fontFamily: "var(--font-mono)" },
  delBtn:     { flexShrink: 0, background: "var(--danger-soft)", border: "1px solid var(--danger)", borderRadius: 5, color: "var(--danger)", cursor: "pointer", fontSize: 11, padding: "5px 8px", fontWeight: 600 },
  actionRow:  { display: "flex", gap: 8 },
  error:      { color: "var(--danger)", fontSize: 12, padding: "8px 12px", background: "var(--danger-soft)", borderRadius: 6 },
  success:    { color: "var(--success)", fontSize: 12, padding: "8px 12px", background: "var(--success-soft)", borderRadius: 6 },
  btnPrimary: { background: "var(--accent)", color: "#fff", border: "none", borderRadius: 6, padding: "9px 18px", fontWeight: 600, fontSize: 13, cursor: "pointer" },
  btnSm:      { background: "var(--bg-surface)", color: "var(--text-sec)", border: "1px solid var(--border)", borderRadius: 6, padding: "6px 12px", fontSize: 12, cursor: "pointer" },
};
