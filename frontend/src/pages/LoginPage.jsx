import { useState } from "react";
import { useAuth } from "../context/AuthContext";

export default function LoginPage() {
  const { login } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError]       = useState("");

  const handleLogin = () => {
    setError("");
    if (!username.trim()) { setError("Enter a username."); return; }
    const err = login(username, password);
    if (err) setError(err);
  };

  return (
    <div style={s.page}>
      <div style={s.card}>
        {/* Brand */}
        <div style={s.brand}>
          <div style={s.brandDot} />
          <div>
            <div style={s.brandName}>Night Market Analytics</div>
            <div style={s.brandSub}>AI-powered crowd monitoring system</div>
          </div>
        </div>

        <div style={s.divider} />

        {/* Form */}
        <div style={s.field}>
          <label style={s.label}>Username</label>
          <input
            style={s.input}
            type="text"
            placeholder="Enter username"
            value={username}
            autoFocus
            onChange={e => { setUsername(e.target.value); setError(""); }}
            onKeyDown={e => e.key === "Enter" && handleLogin()}
          />
        </div>

        <div style={s.field}>
          <label style={s.label}>Password</label>
          <input
            style={s.input}
            type="password"
            placeholder="Enter password"
            value={password}
            onChange={e => { setPassword(e.target.value); setError(""); }}
            onKeyDown={e => e.key === "Enter" && handleLogin()}
          />
        </div>

        {error && <div style={s.error}>{error}</div>}

        <button style={s.loginBtn} onClick={handleLogin}>
          Sign in
        </button>

        <div style={s.hint}>
          Accounts — admin / operator / viewer
        </div>
      </div>
    </div>
  );
}

const s = {
  page:      { display: "flex", alignItems: "center", justifyContent: "center", height: "100vh", background: "var(--bg-base)" },
  card:      { background: "var(--bg-surface)", border: "1px solid var(--border)", borderRadius: 12, padding: 36, width: 380 },
  brand:     { display: "flex", alignItems: "center", gap: 14, marginBottom: 24 },
  brandDot:  { width: 40, height: 40, borderRadius: 10, background: "var(--accent)", flexShrink: 0 },
  brandName: { fontSize: 18, fontWeight: 800, color: "var(--text-pri)", letterSpacing: "-0.02em" },
  brandSub:  { fontSize: 11, color: "var(--text-muted)", marginTop: 2 },
  divider:   { height: 1, background: "var(--border)", marginBottom: 24 },
  field:     { marginBottom: 16 },
  label:     { display: "block", fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-sec)", marginBottom: 6 },
  input:     { width: "100%", background: "var(--bg-base)", border: "1px solid var(--border)", borderRadius: 8, padding: "10px 14px", color: "var(--text-pri)", fontSize: 14, outline: "none", boxSizing: "border-box" },
  error:     { marginBottom: 12, color: "var(--danger)", fontSize: 12, background: "var(--danger-soft)", padding: "8px 12px", borderRadius: 6 },
  loginBtn:  { width: "100%", border: "none", borderRadius: 8, padding: "11px 0", fontWeight: 700, fontSize: 14, color: "#fff", cursor: "pointer", background: "var(--accent)", marginBottom: 16 },
  hint:      { fontSize: 11, color: "var(--text-muted)", textAlign: "center" },
};
