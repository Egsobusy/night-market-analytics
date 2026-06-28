import { NavLink } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

// Nav groups — minRole controls visibility
const NAV = [
  {
    group: "Monitoring",
    items: [
      { to: "/",         label: "Live Feed",   icon: IconLive,     minRole: "user" },
      { to: "/safety",   label: "Heatmap",     icon: IconHeatmap,  minRole: "user" },
      { to: "/captures", label: "Proof",       icon: IconProof,    minRole: "user" },
    ],
  },
  {
    group: "Analytics",
    items: [
      { to: "/analytics", label: "Explorer",     icon: IconExplorer, minRole: "user" },
      { to: "/compare",   label: "Comparison",   icon: IconCompare,  minRole: "user" },
      { to: "/forecast",  label: "Forecast",     icon: IconForecast, minRole: "user" },
      { to: "/demographics", label: "Demographics", icon: IconDemographics, minRole: "user" },
      { to: "/bi",        label: "BI Dashboard", icon: IconBI,       minRole: "operator" },
      { to: "/reports",   label: "Reports",      icon: IconReports,  minRole: "operator" },
    ],
  },
  {
    group: "Management",
    minRole: "operator",
    items: [
      { to: "/lines",   label: "Line Editor",  icon: IconLines,   minRole: "operator" },
      { to: "/weather", label: "Weather",      icon: IconWeather, minRole: "operator" },
      { to: "/cameras", label: "Cameras",      icon: IconCamera,  minRole: "admin" },
      { to: "/settings",label: "Settings",     icon: IconSettings,minRole: "admin" },
      { to: "/data",    label: "Data",         icon: IconData,    minRole: "admin" },
    ],
  },
];

const ROLE_STYLE = {
  admin:    { color: "#e53e3e", bg: "var(--danger-soft)", label: "Admin" },
  operator: { color: "#d69e2e", bg: "var(--warning-soft)", label: "Operator" },
  user:     { color: "#38a169", bg: "var(--success-soft)", label: "User" },
};

export default function Sidebar({ wsStatus }) {
  const { session, logout, hasAccess } = useAuth();
  const role = ROLE_STYLE[session?.role] || ROLE_STYLE.user;
  const wsDot = wsStatus === "open" ? "var(--success)" : wsStatus === "reconnecting" ? "var(--warning)" : "var(--danger)";
  const wsLabel = wsStatus === "open" ? "Connected" : wsStatus === "reconnecting" ? "Reconnecting" : "Disconnected";

  return (
    <aside style={s.sidebar}>
      {/* Brand */}
      <div style={s.brand}>
        <div style={s.brandIcon}>
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none">
            <circle cx="10" cy="10" r="10" fill="var(--accent)" opacity="0.15" />
            <circle cx="10" cy="10" r="4" fill="var(--accent)" />
            <circle cx="10" cy="10" r="7" stroke="var(--accent)" strokeWidth="1" fill="none" opacity="0.5" />
          </svg>
        </div>
        <div>
          <div style={s.brandName}>Night Market</div>
          <div style={s.brandSub}>Analytics</div>
        </div>
      </div>

      {/* Nav groups */}
      <nav style={s.nav}>
        {NAV.map(({ group, items, minRole: groupMinRole }) => {
          const visibleItems = items.filter(item => hasAccess(item.minRole));
          if (visibleItems.length === 0) return null;
          if (groupMinRole && !hasAccess(groupMinRole)) return null;
          return (
            <div key={group} style={s.group}>
              <div style={s.groupLabel}>{group}</div>
              {visibleItems.map(({ to, label, icon: Icon }) => (
                <NavLink
                  key={to}
                  to={to}
                  end
                  style={({ isActive }) => ({
                    ...s.link,
                    ...(isActive ? s.linkActive : {}),
                  })}
                >
                  {({ isActive }) => (
                    <>
                      <span style={{ ...s.linkIcon, color: isActive ? "var(--accent)" : "var(--text-muted)" }}>
                        <Icon />
                      </span>
                      <span>{label}</span>
                    </>
                  )}
                </NavLink>
              ))}
            </div>
          );
        })}
      </nav>

      {/* Spacer */}
      <div style={{ flex: 1 }} />

      {/* Bottom: WS status + role + logout */}
      <div style={s.bottom}>
        {/* WS status */}
        <div style={s.wsRow}>
          <span style={{ ...s.wsDot, background: wsDot }} />
          <span style={s.wsLabel}>{wsLabel}</span>
        </div>

        <div style={s.divider} />

        {/* Role badge + user info */}
        <div style={s.roleRow}>
          <span style={{ ...s.roleBadge, background: role.bg, color: role.color }}>
            {role.label}
          </span>
          <span style={s.roleName}>{session?.name}</span>
        </div>

        {/* Logout */}
        <button style={s.logoutBtn} onClick={logout}>
          <IconLogout />
          Sign out
        </button>
      </div>
    </aside>
  );
}

// ── Inline SVG icons ─────────────────────────────────────────────────────────

function IconLive() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <rect x="1" y="3" width="14" height="10" rx="1.5" stroke="currentColor" strokeWidth="1.5" />
      <circle cx="8" cy="8" r="2" fill="currentColor" />
    </svg>
  );
}

function IconHeatmap() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <rect x="1" y="1" width="6" height="6" rx="1" fill="currentColor" opacity="0.3" />
      <rect x="9" y="1" width="6" height="6" rx="1" fill="currentColor" opacity="0.7" />
      <rect x="1" y="9" width="6" height="6" rx="1" fill="currentColor" opacity="1" />
      <rect x="9" y="9" width="6" height="6" rx="1" fill="currentColor" opacity="0.5" />
    </svg>
  );
}

function IconExplorer() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <polyline points="1,12 5,7 8,9 11,4 15,6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconCompare() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <rect x="2" y="6" width="3.5" height="8" stroke="currentColor" strokeWidth="1.5" />
      <rect x="10.5" y="2" width="3.5" height="12" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

function IconForecast() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <polyline points="1,11 5,7 8,9 15,3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" strokeDasharray="0 0" />
      <polyline points="11,3 15,3 15,7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconDemographics() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <circle cx="5.5" cy="5" r="2.3" stroke="currentColor" strokeWidth="1.5" />
      <circle cx="11" cy="6" r="1.8" stroke="currentColor" strokeWidth="1.5" />
      <path d="M1.5 14c0-2.2 1.8-3.8 4-3.8s4 1.6 4 3.8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <path d="M10 10.6c1.9-.1 4 1.2 4 3.4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

function IconBI() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <rect x="1" y="9"  width="3" height="5" rx="0.5" fill="currentColor" />
      <rect x="6" y="5"  width="3" height="9" rx="0.5" fill="currentColor" />
      <rect x="11" y="2" width="3" height="12" rx="0.5" fill="currentColor" />
    </svg>
  );
}

function IconLines() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <line x1="2" y1="8" x2="14" y2="8" stroke="currentColor" strokeWidth="1.5" strokeDasharray="3 2" />
      <circle cx="5"  cy="5" r="1.5" fill="currentColor" />
      <circle cx="11" cy="11" r="1.5" fill="currentColor" />
    </svg>
  );
}

function IconCamera() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <rect x="1" y="4" width="10" height="8" rx="1.5" stroke="currentColor" strokeWidth="1.5" />
      <polyline points="11,7 15,5 15,11 11,9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconProof() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <rect x="1.5" y="2.5" width="13" height="11" rx="1.5" stroke="currentColor" strokeWidth="1.5" />
      <circle cx="5.5" cy="6" r="1.3" fill="currentColor" />
      <path d="M2 12l3.5-3.5 2.5 2 2.5-2.5L14 11.5" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
    </svg>
  );
}

function IconData() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <ellipse cx="8" cy="3.5" rx="6" ry="2.5" stroke="currentColor" strokeWidth="1.5" />
      <path d="M2 3.5v9c0 1.38 2.69 2.5 6 2.5s6-1.12 6-2.5v-9" stroke="currentColor" strokeWidth="1.5" />
      <path d="M2 8c0 1.38 2.69 2.5 6 2.5s6-1.12 6-2.5" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

function IconReports() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <rect x="2.5" y="1.5" width="11" height="13" rx="1.5" stroke="currentColor" strokeWidth="1.5" />
      <line x1="5" y1="5" x2="11" y2="5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <line x1="5" y1="8" x2="11" y2="8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <line x1="5" y1="11" x2="9" y2="11" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

function IconWeather() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <circle cx="5.5" cy="6" r="2.5" stroke="currentColor" strokeWidth="1.5" />
      <path d="M7 11h5.2a2.3 2.3 0 00.3-4.58A3.2 3.2 0 006.4 6.2" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M6 13.5l-.6 1.2M9 13.5l-.6 1.2M12 13.5l-.6 1.2" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

function IconSettings() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <circle cx="8" cy="8" r="2.2" stroke="currentColor" strokeWidth="1.5" />
      <path d="M8 1.2v1.6M8 13.2v1.6M1.2 8h1.6M13.2 8h1.6M3.2 3.2l1.1 1.1M11.7 11.7l1.1 1.1M12.8 3.2l-1.1 1.1M4.3 11.7l-1.1 1.1"
            stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

function IconLogout() {
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" fill="none" style={{ flexShrink: 0 }}>
      <path d="M5 2H2.5A1.5 1.5 0 001 3.5v7A1.5 1.5 0 002.5 12H5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <polyline points="9,4 13,7 9,10" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <line x1="13" y1="7" x2="5" y2="7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

// ── Styles ────────────────────────────────────────────────────────────────────

const s = {
  sidebar: {
    width: 220,
    flexShrink: 0,
    height: "100vh",
    background: "var(--bg-surface)",
    borderRight: "1px solid var(--border)",
    display: "flex",
    flexDirection: "column",
    padding: "0 0 16px 0",
    position: "sticky",
    top: 0,
    overflowY: "auto",
  },
  brand: {
    display: "flex",
    alignItems: "center",
    gap: 12,
    padding: "20px 20px 18px",
    borderBottom: "1px solid var(--border)",
    marginBottom: 8,
  },
  brandIcon: { flexShrink: 0 },
  brandName: { fontSize: 14, fontWeight: 800, color: "var(--text-pri)", letterSpacing: "-0.02em", lineHeight: 1.2 },
  brandSub:  { fontSize: 11, color: "var(--text-muted)", marginTop: 1 },
  nav: { display: "flex", flexDirection: "column", padding: "0 10px", gap: 4 },
  group: { marginBottom: 6 },
  groupLabel: {
    fontSize: 10,
    fontWeight: 700,
    textTransform: "uppercase",
    letterSpacing: "0.1em",
    color: "var(--text-muted)",
    padding: "8px 10px 4px",
  },
  link: {
    display: "flex",
    alignItems: "center",
    gap: 10,
    padding: "9px 12px",
    borderRadius: 7,
    color: "var(--text-sec)",
    fontWeight: 500,
    fontSize: 13,
    transition: "color 0.12s, background 0.12s",
    cursor: "pointer",
  },
  linkActive: {
    color: "var(--text-pri)",
    background: "var(--bg-card)",
  },
  linkIcon: { display: "flex", alignItems: "center", transition: "color 0.12s" },
  bottom: { padding: "0 14px", display: "flex", flexDirection: "column", gap: 10 },
  wsRow: { display: "flex", alignItems: "center", gap: 8 },
  wsDot: { width: 8, height: 8, borderRadius: "50%", flexShrink: 0 },
  wsLabel: { fontSize: 12, color: "var(--text-muted)" },
  divider: { height: 1, background: "var(--border)" },
  roleRow: { display: "flex", alignItems: "center", gap: 8 },
  roleBadge: { fontSize: 10, fontWeight: 700, letterSpacing: "0.07em", textTransform: "uppercase", padding: "2px 8px", borderRadius: 4, flexShrink: 0 },
  roleName:  { fontSize: 12, color: "var(--text-sec)" },
  logoutBtn: {
    display: "flex",
    alignItems: "center",
    gap: 7,
    background: "none",
    border: "1px solid var(--border)",
    borderRadius: 7,
    padding: "7px 12px",
    color: "var(--text-muted)",
    fontSize: 12,
    cursor: "pointer",
    width: "100%",
    transition: "color 0.12s, border-color 0.12s",
  },
};
