import { useEffect, useState } from "react";

export const THEMES = [
  { id: "midnight", label: "Midnight", swatch: "#5b9aff", dark: true },
  { id: "carbon",   label: "Carbon",   swatch: "#2dd4bf", dark: true },
  { id: "daylight", label: "Daylight", swatch: "#4f46e5", dark: false },
];

const STORAGE_KEY = "nm_theme";

function apply(id) {
  document.documentElement.setAttribute("data-theme", id);
}

// Apply the saved theme as early as possible (module import = before first paint).
const saved = (() => {
  try { return localStorage.getItem(STORAGE_KEY); } catch { return null; }
})();
apply(THEMES.some(t => t.id === saved) ? saved : "midnight");

/** Theme state + setter, persisted to localStorage and reflected on <html>. */
export default function useTheme() {
  const [theme, setThemeState] = useState(
    THEMES.some(t => t.id === saved) ? saved : "midnight"
  );

  useEffect(() => { apply(theme); }, [theme]);

  const setTheme = (id) => {
    setThemeState(id);
    try { localStorage.setItem(STORAGE_KEY, id); } catch { /* ignore */ }
  };

  return [theme, setTheme];
}
