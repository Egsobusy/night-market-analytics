/**
 * PageHeader — consistent page title block used across all pages.
 * `actions` renders right-aligned (filters, buttons, stats).
 */
export default function PageHeader({ title, subtitle, actions }) {
  return (
    <header style={s.wrap}>
      <div style={{ minWidth: 0 }}>
        <h1 style={s.title}>{title}</h1>
        {subtitle && <p style={s.subtitle}>{subtitle}</p>}
      </div>
      {actions && <div style={s.actions}>{actions}</div>}
    </header>
  );
}

const s = {
  wrap: {
    display: "flex",
    alignItems: "flex-end",
    justifyContent: "space-between",
    gap: 16,
    flexWrap: "wrap",
    paddingBottom: 14,
    marginBottom: 16,
    borderBottom: "1px solid var(--border)",
    flexShrink: 0,
  },
  title: {
    fontSize: 18,
    fontWeight: 700,
    letterSpacing: "-0.015em",
    color: "var(--text-pri)",
    lineHeight: 1.25,
  },
  subtitle: { fontSize: 12.5, color: "var(--text-sec)", marginTop: 3, maxWidth: 640 },
  actions: { display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" },
};
