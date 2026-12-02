import { useState } from "react";
import { KeyRound, LogOut, UserCircle } from "lucide-react";
import { Card, CardHeader, Notice, PageHeader, Spinner, useToast } from "../components/ui";
import { ROLE_LABELS, useAuth } from "../hooks/useAuth";
import { api } from "../services/api";

// The signed-in user's own account: role, permissions and password change. `forced` = the account must pick a new password first.
export default function AccountPage({ forced = false }) {
  const { user, signOut, refresh } = useAuth();
  const toast = useToast();
  const [form, setForm] = useState({ current: "", next: "", again: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  async function submit(e) {
    e.preventDefault();
    setError("");
    if (form.next !== form.again) return setError("The new passwords do not match.");
    setBusy(true);
    try {
      await api.changePassword(form.current, form.next);
      setForm({ current: "", next: "", again: "" });
      toast?.success?.("Password changed.");
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const body = (
    <div className="mx-auto grid w-full max-w-3xl gap-4 md:grid-cols-2">
      {!forced && user && (
        <Card className="space-y-3 p-5">
          <CardHeader icon={UserCircle} title={user.display_name || user.username} subtitle={`@${user.username}`} />
          <p className="text-sm text-muted">Role: <strong className="text-fg" data-testid="account-role">{ROLE_LABELS[user.role] || user.role}</strong></p>
          <div>
            <p className="mb-1 text-xs uppercase tracking-wide text-muted">What this role can do</p>
            <ul className="flex flex-wrap gap-1.5" aria-label="Permissions">
              {(user.permissions || []).map((p) => <li key={p} className="badge badge-neutral">{p}</li>)}
            </ul>
          </div>
        </Card>
      )}
      <Card className="space-y-3 p-5">
        <CardHeader icon={KeyRound} title={forced ? "Choose a new password" : "Change password"} subtitle={forced ? "Your administrator gave you a temporary password. Set your own to continue." : "Other sessions of this account are signed out."} />
        <form onSubmit={submit} className="space-y-3" aria-label="Change password">
          <label className="block text-sm"><span className="mb-1 block text-muted">{forced ? "Temporary password" : "Current password"}</span>
            <input className="w-full" type="password" value={form.current} onChange={set("current")} autoComplete="current-password" required /></label>
          <label className="block text-sm"><span className="mb-1 block text-muted">New password</span>
            <input className="w-full" type="password" value={form.next} onChange={set("next")} autoComplete="new-password" required minLength={8} /></label>
          <label className="block text-sm"><span className="mb-1 block text-muted">Repeat new password</span>
            <input className="w-full" type="password" value={form.again} onChange={set("again")} autoComplete="new-password" required /></label>
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          <button type="submit" className="btn btn-primary w-full" disabled={busy || !form.current || !form.next}>{busy ? <Spinner className="h-4 w-4" /> : "Change password"}</button>
        </form>
      </Card>
    </div>
  );

  if (!forced) return (<><PageHeader title="My account" description="Your role and password." icon={UserCircle} />{body}</>);
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-4 p-4">
      <Notice tone="warning" className="max-w-xl">You must choose a new password before using the platform.</Notice>
      {body}
      <button type="button" className="btn btn-ghost text-sm" onClick={signOut}><LogOut className="h-4 w-4" aria-hidden="true" /> Sign out</button>
    </main>
  );
}
