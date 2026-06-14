import { useEffect, useState } from "react";
import { fetchSettings, updateSettings } from "../api/http";
import PageHeader from "../components/PageHeader";

const MODELS = [
  { value: "yolo26", label: "YOLO26m (finetuned)" },
  { value: "rtdetr", label: "RT-DETR-L (finetuned)" },
];

// 0.20 floor matches the nvinfer pre-cluster-threshold; below it the detector
// never produces the box so the UI gate has nothing to act on.
const THR_MIN = 0.2;
const THR_MAX = 0.95;
const THR_STEP = 0.05;

const CLASSES = [
  { key: "thr_person",     label: "Person",     color: "var(--success)" },
  { key: "thr_car",        label: "Car",        color: "var(--accent)" },
  { key: "thr_motorcycle", label: "Motorcycle", color: "var(--warning)" },
];

export default function SettingsPage() {
  const [form, setForm]   = useState(null);   // working copy
  const [saved, setSaved] = useState(null);   // last-persisted snapshot
  const [busy, setBusy]   = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    fetchSettings()
      .then(r => { setForm(r.data); setSaved(r.data); })
      .catch(() => setError("Could not load settings."));
  }, []);

  const dirty = form && saved && (
    form.model !== saved.model ||
    CLASSES.some(c => Number(form[c.key]) !== Number(saved[c.key]))
  );

  const setThr = (key, v) => setForm(f => ({ ...f, [key]: v }));

  const doSave = async () => {
    setBusy(true); setError(""); setNotice("");
    const modelChanged = form.model !== saved.model;
    // Validate the typed thresholds before sending.
    for (const c of CLASSES) {
      const n = Number(form[c.key]);
      if (Number.isNaN(n) || n < THR_MIN || n > THR_MAX) {
        setError(`${c.label} threshold must be a number between ${THR_MIN.toFixed(2)} and ${THR_MAX.toFixed(2)}.`);
        setBusy(false);
        return;
      }
    }
    try {
      const r = await updateSettings({
        model: form.model,
        thr_person: Number(form.thr_person),
        thr_car: Number(form.thr_car),
        thr_motorcycle: Number(form.thr_motorcycle),
      });
      setForm(r.data); setSaved(r.data);
      setNotice(modelChanged
        ? `Model set to ${form.model}. The pipeline reloads the TensorRT engine — streams come back in ~30–45 s.`
        : "Thresholds saved — applied live within ~5 s.");
    } catch (e) {
      setError(e.response?.data?.detail?.[0]?.msg || e.response?.data?.detail || "Save failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={s.page}>
      <PageHeader
        title="Pipeline Settings"
        subtitle="Detection model and per-class confidence thresholds. Thresholds apply live; switching the model reloads the pipeline."
      />

      {form === null ? (
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>Loading…</div>
      ) : (
        <div className="card" style={s.formCard}>
          {/* Model */}
          <label style={s.label}>
            Detection model
            <select
              style={s.select}
              value={form.model}
              onChange={e => setForm(f => ({ ...f, model: e.target.value }))}
            >
              {MODELS.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </label>
          <div style={s.hint}>
            Changing the model can't hot-swap a live engine — saving triggers an automatic
            pipeline reload (~30–45 s warmup). No manual restart needed.
          </div>

          <div style={s.divider} />

          {/* Thresholds */}
          <div style={s.sectionTitle}>Confidence thresholds</div>
          <div style={s.hint}>
            A detection below its class threshold is dropped — its box, count and heatmap
            contribution all disappear. Range {THR_MIN.toFixed(2)}–{THR_MAX.toFixed(2)}.
          </div>

          {CLASSES.map(c => (
            <div key={c.key} style={s.thrRow}>
              <span style={{ ...s.dot, background: c.color }} />
              <span style={s.thrLabel}>{c.label}</span>
              <input
                type="number"
                min={THR_MIN} max={THR_MAX} step={THR_STEP}
                value={form[c.key]}
                onChange={e => setThr(c.key, e.target.value)}
                style={s.thrInput}
              />
            </div>
          ))}

          {error  && <div style={s.error}>{error}</div>}
          {notice && <div style={s.success}>{notice}</div>}

          <div style={s.actions}>
            <button
              style={{ ...s.btnPrimary, opacity: busy || !dirty ? 0.5 : 1, cursor: busy || !dirty ? "default" : "pointer" }}
              onClick={doSave}
              disabled={busy || !dirty}
            >
              {busy ? "Saving…" : "Save & apply"}
            </button>
            {dirty && !busy && (
              <button style={s.btnSm} onClick={() => setForm(saved)}>Reset</button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

const s = {
  page:        { padding: 24, maxWidth: 720, margin: "0 auto" },
  formCard:    { display: "flex", flexDirection: "column", gap: 12, padding: 20 },
  label:       { display: "flex", flexDirection: "column", gap: 5, fontSize: 11, fontWeight: 600, color: "var(--text-sec)", textTransform: "uppercase", letterSpacing: "0.06em" },
  select:      { background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "8px 9px", color: "var(--text-pri)", fontSize: 13 },
  hint:        { fontSize: 12, color: "var(--text-muted)", lineHeight: 1.5 },
  divider:     { height: 1, background: "var(--border)", margin: "6px 0" },
  sectionTitle:{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-sec)" },
  thrRow:      { display: "flex", alignItems: "center", gap: 10, padding: "4px 0" },
  dot:         { width: 9, height: 9, borderRadius: "50%", flexShrink: 0 },
  thrLabel:    { fontSize: 13, fontWeight: 600, color: "var(--text-pri)", flex: 1 },
  thrInput:    { width: 96, background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 6, padding: "7px 9px", color: "var(--text-pri)", fontSize: 13, fontVariantNumeric: "tabular-nums" },
  actions:     { display: "flex", alignItems: "center", gap: 10, marginTop: 6 },
  btnPrimary:  { background: "var(--accent)", color: "#fff", border: "none", borderRadius: 6, padding: "9px 18px", fontWeight: 700, fontSize: 13, cursor: "pointer", opacity: 1 },
  btnSm:       { background: "var(--bg-surface)", color: "var(--text-sec)", border: "1px solid var(--border)", borderRadius: 6, padding: "8px 14px", fontSize: 12, cursor: "pointer" },
  error:       { color: "var(--danger)", fontSize: 12, padding: "8px 12px", background: "var(--danger-soft)", borderRadius: 6 },
  success:     { color: "var(--success)", fontSize: 12, padding: "8px 12px", background: "var(--success-soft)", borderRadius: 6 },
};
