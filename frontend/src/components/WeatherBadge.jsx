import { useEffect, useState } from "react";
import { fetchWeatherCurrent } from "../api/http";

// Shared style for the 4 weather categories (icon + accent colour).
export const WEATHER_META = {
  Clear:  { icon: "☀️", color: "#d69e2e", label: "Clear" },
  Cloudy: { icon: "☁️", color: "#718096", label: "Cloudy" },
  Rain:   { icon: "🌧️", color: "#4f8ef7", label: "Rain" },
  Storm:  { icon: "⛈️", color: "#805ad5", label: "Storm" },
};

const POLL_MS = 5 * 60 * 1000;

function sinceLabel(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** Compact current-weather chip. Polls /api/weather/current every ~5 min. */
export default function WeatherBadge() {
  const [w, setW] = useState(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let alive = true;
    const load = () =>
      fetchWeatherCurrent()
        .then(r => { if (alive) { setW(r.data); setLoaded(true); } })
        .catch(() => { if (alive) setLoaded(true); });
    load();
    const id = setInterval(load, POLL_MS);
    return () => { alive = false; clearInterval(id); };
  }, []);

  if (!loaded) return null;
  if (!w) {
    return <span style={{ ...s.chip, color: "var(--text-muted)" }}>Weather: —</span>;
  }
  const meta = WEATHER_META[w.weather_type] || { icon: "🌡️", color: "var(--text-sec)", label: w.weather_type };
  return (
    <span style={{ ...s.chip, borderColor: meta.color }} title={`Since ${sinceLabel(w.start_time)}`}>
      <span style={{ fontSize: 15 }}>{meta.icon}</span>
      <span style={{ color: meta.color, fontWeight: 700 }}>{meta.label}</span>
      {w.temperature_c != null && (
        <span style={{ color: "var(--text-sec)" }}>{Math.round(w.temperature_c)}°C</span>
      )}
      <span style={{ color: "var(--text-muted)", fontSize: 11 }}>· since {sinceLabel(w.start_time)}</span>
    </span>
  );
}

const s = {
  chip: {
    display: "inline-flex", alignItems: "center", gap: 6,
    border: "1px solid var(--border)", borderRadius: 999,
    padding: "4px 12px", fontSize: 12.5, background: "var(--bg-card)",
  },
};
