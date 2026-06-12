import { NavLink } from "react-router-dom";

const LINKS = [
  { to: "/",          label: "Live" },
  { to: "/bi",        label: "BI" },
  { to: "/analytics", label: "Analytics" },
  { to: "/safety",    label: "Safety" },
  { to: "/cameras",   label: "Cameras" },
  { to: "/lines",     label: "Lines" },
];

export default function Navbar({ wsStatus }) {
  const dot = wsStatus === "open" ? "var(--success)" : wsStatus === "reconnecting" ? "var(--warning)" : "var(--danger)";

  return (
    <nav style={styles.nav}>
      <span style={styles.brand}>Night Market Analytics</span>
      <ul style={styles.links}>
        {LINKS.map(({ to, label }) => (
          <li key={to}>
            <NavLink
              to={to}
              end
              style={({ isActive }) => ({ ...styles.link, ...(isActive ? styles.active : {}) })}
            >
              {label}
            </NavLink>
          </li>
        ))}
      </ul>
      <span style={styles.ws}>
        <span style={{ ...styles.dot, background: dot }} />
        {wsStatus === "open" ? "Live" : wsStatus === "reconnecting" ? "Reconnecting…" : "Connecting…"}
      </span>
    </nav>
  );
}

const styles = {
  nav: {
    display: "flex",
    alignItems: "center",
    gap: 24,
    padding: "0 24px",
    height: 52,
    background: "var(--bg-surface)",
    borderBottom: "1px solid var(--border)",
    position: "sticky",
    top: 0,
    zIndex: 100,
  },
  brand: {
    fontWeight: 700,
    fontSize: 15,
    letterSpacing: "-0.01em",
    color: "var(--accent)",
    marginRight: 8,
  },
  links: { display: "flex", gap: 4, listStyle: "none", flex: 1 },
  link: {
    display: "block",
    padding: "4px 12px",
    borderRadius: 6,
    color: "var(--text-sec)",
    fontWeight: 500,
    transition: "color 0.15s, background 0.15s",
  },
  active: { color: "var(--text-pri)", background: "var(--bg-card)" },
  ws: {
    display: "flex",
    alignItems: "center",
    gap: 6,
    fontSize: 12,
    color: "var(--text-sec)",
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: "50%",
    display: "inline-block",
  },
};
