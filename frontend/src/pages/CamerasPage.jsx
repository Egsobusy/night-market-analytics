import { useEffect, useState } from "react";
import { fetchCameras, createCamera, updateCamera, deleteCamera } from "../api/http";
import PageHeader from "../components/PageHeader";

const EMPTY_FORM = { name: "", uri: "", enabled: true, capture: true, sort_order: 0 };

export default function CamerasPage() {
  const [cameras, setCameras] = useState([]);
  const [form, setForm]       = useState(EMPTY_FORM);
  const [editId, setEditId]   = useState(null);
  const [error, setError]     = useState("");
  const [saving, setSaving]   = useState(false);

  const load = () => fetchCameras().then(r => setCameras(r.data)).catch(() => {});

  useEffect(() => { load(); }, []);

  const resetForm = () => { setForm(EMPTY_FORM); setEditId(null); setError(""); };

  const startEdit = (cam) => {
    setForm({ name: cam.name, uri: cam.uri, enabled: cam.enabled, capture: cam.capture ?? true, sort_order: cam.sort_order });
    setEditId(cam.id);
    setError("");
  };

  // Quick per-camera proof toggle from the table (no restart needed — the edge
  // hot-reloads capture flags within 5 s).
  const toggleCapture = async (cam) => {
    await updateCamera(cam.id, { capture: !cam.capture }).catch(() => {});
    load();
  };

  const handleSave = async () => {
    if (!form.name.trim() || !form.uri.trim()) {
      setError("Name and URI are required.");
      return;
    }
    setSaving(true);
    try {
      if (editId) {
        await updateCamera(editId, form);
      } else {
        await createCamera(form);
      }
      resetForm();
      load();
    } catch (e) {
      setError(e.response?.data?.detail || "Save failed.");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id) => {
    if (!window.confirm("Delete this camera?")) return;
    await deleteCamera(id).catch(() => {});
    load();
  };

  return (
    <div style={s.page}>
      <PageHeader
        title="Camera Management"
        subtitle="Add, edit or disable cameras (camera/URI changes need a pipeline restart). The Proof toggle controls whether each camera stores annotated crossing snapshots — it applies live within 5 s."
      />

      {/* Table */}
      <div className="card" style={s.tableCard}>
        <table style={s.table}>
          <thead>
            <tr>
              {["Order", "Name", "Type", "URI", "Enabled", "Proof", "Actions"].map(h => (
                <th key={h} style={s.th}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {cameras.length === 0 && (
              <tr><td colSpan={7} style={{ ...s.td, color: "var(--text-muted)", textAlign: "center" }}>No cameras yet.</td></tr>
            )}
            {cameras.map(cam => (
              <tr key={cam.id} style={s.tr}>
                <td style={s.td}>{cam.sort_order}</td>
                <td style={{ ...s.td, fontWeight: 600 }}>{cam.name}</td>
                <td style={s.td}>
                  <span style={{ ...s.badge, background: cam.type === "rtsp" ? "#1a2d3a" : "#1a2d1a", color: cam.type === "rtsp" ? "var(--accent)" : "var(--success)" }}>
                    {cam.type}
                  </span>
                </td>
                <td style={{ ...s.td, fontFamily: "var(--font-mono)", fontSize: 11, maxWidth: 320, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {cam.uri}
                </td>
                <td style={s.td}>
                  <span style={{ color: cam.enabled ? "var(--success)" : "var(--danger)" }}>
                    {cam.enabled ? "Yes" : "No"}
                  </span>
                </td>
                <td style={s.td}>
                  <button
                    style={{ ...s.toggle, ...(cam.capture ? s.toggleOn : s.toggleOff) }}
                    onClick={() => toggleCapture(cam)}
                    title="Store annotated proof snapshots for this camera's crossings"
                  >
                    {cam.capture ? "● On" : "○ Off"}
                  </button>
                </td>
                <td style={s.td}>
                  <button style={s.btnSm} onClick={() => startEdit(cam)}>Edit</button>
                  <button style={{ ...s.btnSm, ...s.btnDanger }} onClick={() => handleDelete(cam.id)}>Delete</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Form */}
      <div className="card" style={s.formCard}>
        <h3 style={s.subheading}>{editId ? "Edit Camera" : "Add Camera"}</h3>
        {error && <div style={s.error}>{error}</div>}
        <div style={s.grid}>
          <label style={s.label}>
            Name
            <input
              style={s.input}
              value={form.name}
              placeholder="cam0"
              onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
            />
          </label>
          <label style={s.label}>
            Sort order
            <input
              style={s.input}
              type="number"
              value={form.sort_order}
              onChange={e => setForm(f => ({ ...f, sort_order: parseInt(e.target.value) || 0 }))}
            />
          </label>
          <label style={{ ...s.label, gridColumn: "1 / -1" }}>
            URI <span style={s.hint}>(file:///… or rtsp://user:pass@host/…)</span>
            <input
              style={s.input}
              value={form.uri}
              placeholder="rtsp://user:password@192.168.1.1:554/stream"
              onChange={e => setForm(f => ({ ...f, uri: e.target.value }))}
            />
          </label>
          <label style={s.label}>
            Enabled
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={e => setForm(f => ({ ...f, enabled: e.target.checked }))}
              style={{ marginTop: 6, width: 16, height: 16 }}
            />
          </label>
          <label style={s.label}>
            Store proof snapshots
            <input
              type="checkbox"
              checked={form.capture}
              onChange={e => setForm(f => ({ ...f, capture: e.target.checked }))}
              style={{ marginTop: 6, width: 16, height: 16 }}
            />
          </label>
        </div>
        <div style={s.actions}>
          <button style={s.btnPrimary} onClick={handleSave} disabled={saving}>
            {saving ? "Saving…" : editId ? "Update" : "Add Camera"}
          </button>
          {editId && <button style={s.btnSm} onClick={resetForm}>Cancel</button>}
        </div>
      </div>
    </div>
  );
}

const s = {
  page:     { padding: 24, maxWidth: 1100, margin: "0 auto" },
  heading:  { fontSize: 20, fontWeight: 700, marginBottom: 4, color: "var(--text-pri)" },
  note:     { fontSize: 12, color: "var(--text-muted)", marginBottom: 20 },
  subheading: { fontSize: 14, fontWeight: 600, marginBottom: 14, color: "var(--text-sec)" },
  tableCard:{ padding: 0, overflowX: "auto", marginBottom: 20 },
  table:    { width: "100%", borderCollapse: "collapse" },
  th:       { padding: "10px 14px", textAlign: "left", fontSize: 11, fontWeight: 600, letterSpacing: "0.07em", textTransform: "uppercase", color: "var(--text-muted)", borderBottom: "1px solid var(--border)" },
  tr:       { borderBottom: "1px solid var(--border)" },
  td:       { padding: "10px 14px", fontSize: 13, color: "var(--text-pri)", verticalAlign: "middle" },
  badge:    { padding: "2px 8px", borderRadius: 4, fontSize: 11, fontWeight: 600, letterSpacing: "0.05em" },
  formCard: { padding: 20 },
  grid:     { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16, marginBottom: 16 },
  label:    { display: "flex", flexDirection: "column", gap: 6, fontSize: 12, fontWeight: 600, color: "var(--text-sec)" },
  hint:     { fontWeight: 400, color: "var(--text-muted)" },
  input:    { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "7px 10px", color: "var(--text-pri)", fontSize: 13, outline: "none" },
  error:    { color: "var(--danger)", fontSize: 12, marginBottom: 12, padding: "8px 12px", background: "var(--danger-soft)", borderRadius: 6 },
  actions:  { display: "flex", gap: 8, alignItems: "center" },
  btnPrimary: { background: "var(--accent)", color: "#fff", border: "none", borderRadius: 6, padding: "8px 18px", fontWeight: 600, fontSize: 13, cursor: "pointer" },
  btnSm:    { background: "var(--bg-surface)", color: "var(--text-sec)", border: "1px solid var(--border)", borderRadius: 6, padding: "5px 12px", fontSize: 12, cursor: "pointer" },
  btnDanger:{ background: "var(--danger-soft)", color: "var(--danger)", borderColor: "var(--danger)" },
  toggle:   { border: "1px solid var(--border)", borderRadius: 999, padding: "3px 12px", fontSize: 11, fontWeight: 600, cursor: "pointer" },
  toggleOn: { background: "var(--success-soft)", color: "var(--success)", borderColor: "var(--success)" },
  toggleOff:{ background: "var(--bg-surface)", color: "var(--text-muted)" },
};
