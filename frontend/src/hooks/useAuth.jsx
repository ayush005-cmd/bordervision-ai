// Who is signed in and what they may do. The server is always the authority: it refuses anything the role may not do.
// This context only decides what the interface offers, so people are not shown buttons that would be refused.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { UNAUTHORIZED_EVENT, api } from "../services/api";

// Outside an AuthProvider (component tests that render one widget on its own) every action is offered; the real app
// always mounts the provider (see Root.jsx), and the backend enforces permissions regardless.
const OPEN = { status: "authenticated", user: null, can: () => true, signIn: async () => {}, signOut: async () => {}, refresh: async () => {} };
const AuthContext = createContext(OPEN);

export const ROLE_LABELS = { admin: "Admin", operator: "Operator", analyst: "Analyst", viewer: "Viewer", demo_viewer: "Demo viewer" };

export function AuthProvider({ children }) {
  const [state, setState] = useState({ status: "loading", user: null });

  const refresh = useCallback(async () => {
    try {
      const user = await api.me();
      setState({ status: "authenticated", user });
    } catch (e) {
      // 401 = not signed in. A password-change requirement still means signed in (the user is fetched by /auth/me, which stays open).
      setState({ status: e.status === 0 ? "unreachable" : "anonymous", user: null });
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  useEffect(() => {
    const onExpired = () => setState((s) => (s.status === "authenticated" ? { status: "anonymous", user: null, expired: true } : s));
    window.addEventListener(UNAUTHORIZED_EVENT, onExpired);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onExpired);
  }, []);

  const signIn = useCallback(async (username, password) => {
    const { user } = await api.login(username, password);
    setState({ status: "authenticated", user });
    return user;
  }, []);

  const signOut = useCallback(async () => {
    try { await api.logout(); } catch { /* the session may already be gone; either way the user is signed out here */ }
    setState({ status: "anonymous", user: null });
  }, []);

  const value = useMemo(() => {
    const perms = new Set(state.user?.permissions || []);
    return { ...state, can: (p) => perms.has(p), signIn, signOut, refresh };
  }, [state, signIn, signOut, refresh]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
