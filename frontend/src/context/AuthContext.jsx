import { createContext, useContext, useState, useCallback } from "react";

const ROLE_LEVELS = { user: 1, operator: 2, admin: 3 };

// Hardcoded accounts — username: { password, role, displayName }
const ACCOUNTS = {
  admin:    { password: "admin123",  role: "admin",    displayName: "Admin" },
  operator: { password: "oper123",   role: "operator", displayName: "Operator" },
  viewer:   { password: "viewer",    role: "user",     displayName: "Viewer" },
};

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [session, setSession] = useState(() => {
    try {
      const saved = sessionStorage.getItem("nm_session");
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });

  const login = useCallback((username, password) => {
    const acct = ACCOUNTS[username.trim().toLowerCase()];
    if (!acct) return "Account not found.";
    if (acct.password !== password) return "Incorrect password.";
    const s = { username: username.trim().toLowerCase(), name: acct.displayName, role: acct.role };
    sessionStorage.setItem("nm_session", JSON.stringify(s));
    setSession(s);
    return null;
  }, []);

  const logout = useCallback(() => {
    sessionStorage.removeItem("nm_session");
    setSession(null);
  }, []);

  const hasAccess = useCallback((minRole) => {
    if (!session) return false;
    return (ROLE_LEVELS[session.role] || 0) >= (ROLE_LEVELS[minRole] || 99);
  }, [session]);

  return (
    <AuthContext.Provider value={{ session, login, logout, hasAccess }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
