import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { Card, Notice, Spinner } from "../components/ui";
import { useAuth } from "../hooks/useAuth";
import { api } from "../services/api";
import { ThemeQuickSwitch } from "../components/Layout";

// Sign in, or create a read-only DEMO VIEWER account (the only role public registration can create).
export default function LoginPage({ unreachable = false }) {
  const { signIn, refresh, expired } = useAuth();
  const [mode, setMode] = useState("login");
  const [config, setConfig] = useState(null);
  const [form, setForm] = useState({ username: "", password: "", display_name: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  useEffect(() => {
    api.authConfig().then(setConfig).catch(() => setConfig({ registration_enabled: false, password_min_length: 10 }));
  }, []);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    setInfo("");
    try {
      if (mode === "register") {
        await api.register({ username: form.username, password: form.password, display_name: form.display_name || undefined });
        await signIn(form.username, form.password);
      } else {
        await signIn(form.username, form.password);
      }
    } catch (err) {
      setError(err.message);
      if (err.status === 0) refresh();
    } finally {
      setBusy(false);
    }
  }

  const registering = mode === "register";
  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-5 flex items-center justify-center gap-2.5">
          <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/15 text-primary"><ShieldCheck className="h-5 w-5" aria-hidden="true" /></span>
          <div className="leading-tight">
            <h1 className="font-display text-lg font-semibold text-fg">BorderVision AI</h1>
            <p className="text-xs text-muted">Video analytics platform</p>
          </div>
        </div>
        <Card className="space-y-4 p-5">
          <h2 className="text-base text-fg">{registering ? "Create a demo account" : "Sign in"}</h2>
          {unreachable && <Notice tone="danger">Cannot reach the backend. Is the server running?</Notice>}
          {expired && !error && <Notice tone="warning">Your session ended. Please sign in again.</Notice>}
          {registering && <Notice>Public sign-up creates a read-only <strong>Demo viewer</strong>. Operators, analysts and admins are created by an administrator.</Notice>}
          <form onSubmit={submit} className="space-y-3" aria-label={registering ? "Create demo account" : "Sign in"}>
            <label className="block text-sm">
              <span className="mb-1 block text-muted">Username</span>
              <input className="w-full" type="text" value={form.username} onChange={set("username")} autoComplete="username" autoCapitalize="none" required maxLength={64} />
            </label>
            {registering && (
              <label className="block text-sm">
                <span className="mb-1 block text-muted">Display name (optional)</span>
                <input className="w-full" type="text" value={form.display_name} onChange={set("display_name")} maxLength={80} />
              </label>
            )}
            <label className="block text-sm">
              <span className="mb-1 block text-muted">Password</span>
              <input className="w-full" type="password" value={form.password} onChange={set("password")} required maxLength={256}
                autoComplete={registering ? "new-password" : "current-password"} />
            </label>
            {registering && <p className="-mt-2 text-xs text-muted">At least {config?.password_min_length || 10} characters.</p>}
            {error && <p role="alert" className="text-sm text-danger">{error}</p>}
            {info && <p role="status" className="text-sm text-muted">{info}</p>}
            <button type="submit" className="btn btn-primary w-full" disabled={busy || !form.username || !form.password}>
              {busy ? <Spinner className="h-4 w-4" /> : registering ? "Create account" : "Sign in"}
            </button>
          </form>
          {config?.registration_enabled && (
            <button type="button" className="btn btn-ghost w-full text-sm" onClick={() => { setMode(registering ? "login" : "register"); setError(""); }}>
              {registering ? "Already have an account? Sign in" : "Create a demo account"}
            </button>
          )}
        </Card>
        <div className="mt-4 flex justify-center"><ThemeQuickSwitch /></div>
        <p className="mt-3 text-center text-xs text-muted">Academic prototype. No facial or identity recognition is performed.</p>
      </div>
    </main>
  );
}
