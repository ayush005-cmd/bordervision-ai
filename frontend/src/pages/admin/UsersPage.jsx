import { useCallback, useEffect, useState } from "react";
import { KeyRound, LogOut, UserPlus, Users } from "lucide-react";
import { Badge, Card, CardHeader, ErrorState, LoadingBlock, Notice, PageHeader, Spinner, useToast } from "../../components/ui";
import { ROLE_LABELS, useAuth } from "../../hooks/useAuth";
import { api } from "../../services/api";

const ROLE_TONE = { admin: "danger", operator: "info", analyst: "success", viewer: "neutral", demo_viewer: "warning" };

// Admin-only user management: create, change role, activate/deactivate, reset password, revoke sessions.
export default function UsersPage() {
  const { user: me } = useAuth();
  const toast = useToast();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [secret, setSecret] = useState(null); // a temporary password, shown once
  const [form, setForm] = useState({ username: "", display_name: "", role: "operator" });
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState("");

  const load = useCallback(async () => {
    try { setData(await api.listUsers()); setError(""); } catch (e) { setError(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function create(e) {
    e.preventDefault();
    setCreating(true);
    setFormError("");
    try {
      const u = await api.createUser({ username: form.username, role: form.role, display_name: form.display_name || undefined });
      setSecret({ username: u.username, password: u.temporary_password });
      setForm({ username: "", display_name: "", role: form.role });
      await load();
    } catch (err) { setFormError(err.message); } finally { setCreating(false); }
  }

  async function act(u, fn, okMessage) {
    setBusyId(u.id);
    try { const r = await fn(); toast.success(okMessage); await load(); return r; }
    catch (err) { toast.error(err.message); } finally { setBusyId(null); }
  }

  const resetPassword = async (u) => {
    if (!window.confirm(`Reset the password of ${u.username}? They will be signed out everywhere.`)) return;
    const r = await act(u, () => api.resetUserPassword(u.id), `Password reset for ${u.username}.`);
    if (r) setSecret({ username: u.username, password: r.temporary_password });
  };

  return (
    <>
      <PageHeader title="Users" description="Create accounts, change roles, deactivate users and end sessions. Every change is written to the audit log." icon={Users} />
      {secret && (
        <Notice tone="warning" className="mb-4">
          <div role="status" data-testid="temp-password">
            Temporary password for <strong>{secret.username}</strong> (shown once; they must change it at first sign-in):{" "}
            <code className="select-all rounded bg-elevated px-1.5 py-0.5">{secret.password}</code>{" "}
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSecret(null)}>Done</button>
          </div>
        </Notice>
      )}
      <div className="grid gap-4 xl:grid-cols-[22rem_1fr]">
        <Card className="space-y-3 p-5 xl:self-start">
          <CardHeader icon={UserPlus} title="New user" subtitle="A temporary password is generated for you to hand over." />
          <form onSubmit={create} className="space-y-3" aria-label="Create user">
            <label className="block text-sm"><span className="mb-1 block text-muted">Username</span>
              <input className="w-full" type="text" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} autoCapitalize="none" required maxLength={64} /></label>
            <label className="block text-sm"><span className="mb-1 block text-muted">Display name (optional)</span>
              <input className="w-full" type="text" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} maxLength={80} /></label>
            <label className="block text-sm"><span className="mb-1 block text-muted">Role</span>
              <select className="w-full" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} aria-label="Role">
                {(data?.roles || []).map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
              </select></label>
            {formError && <p role="alert" className="text-sm text-danger">{formError}</p>}
            <button type="submit" className="btn btn-primary w-full" disabled={creating || !form.username}>{creating ? <Spinner className="h-4 w-4" /> : "Create user"}</button>
          </form>
        </Card>
        <Card className="overflow-x-auto p-0">
          {error ? <ErrorState message={error} onRetry={load} /> : !data ? <LoadingBlock label="Loading users…" /> : (
            <table className="data-table w-full" aria-label="Users">
              <thead><tr><th>User</th><th>Role</th><th>Status</th><th>Last sign-in</th><th className="text-right">Actions</th></tr></thead>
              <tbody>
                {data.items.map((u) => {
                  const self = me && u.id === me.id;
                  return (
                    <tr key={u.id} data-testid={`user-row-${u.username}`}>
                      <td><div className="font-medium text-fg">{u.display_name || u.username}</div><div className="text-xs text-muted">@{u.username}{self ? " (you)" : ""}</div></td>
                      <td>
                        <select aria-label={`Role of ${u.username}`} value={u.role} disabled={busyId === u.id}
                          onChange={(e) => act(u, () => api.updateUser(u.id, { role: e.target.value }), `${u.username} is now ${ROLE_LABELS[e.target.value]}.`)}>
                          {data.roles.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                        </select>
                      </td>
                      <td>
                        <Badge tone={u.is_active ? "success" : "neutral"}>{u.is_active ? "Active" : "Deactivated"}</Badge>
                        {u.must_change_password && <Badge tone={ROLE_TONE.demo_viewer} className="ml-1">Must change password</Badge>}
                      </td>
                      <td className="text-xs text-muted">{u.last_login_at ? new Date(u.last_login_at).toLocaleString() : "never"}</td>
                      <td className="whitespace-nowrap text-right">
                        <button type="button" className="btn btn-ghost btn-sm" disabled={busyId === u.id}
                          onClick={() => act(u, () => api.updateUser(u.id, { is_active: !u.is_active }), `${u.username} ${u.is_active ? "deactivated" : "activated"}.`)}>
                          {u.is_active ? "Deactivate" : "Activate"}
                        </button>
                        <button type="button" className="btn btn-ghost btn-sm" disabled={busyId === u.id} onClick={() => resetPassword(u)}><KeyRound className="h-3.5 w-3.5" aria-hidden="true" /> Reset password</button>
                        <button type="button" className="btn btn-ghost btn-sm" disabled={busyId === u.id}
                          onClick={() => act(u, () => api.revokeUserSessions(u.id), `Sessions of ${u.username} ended.`)}><LogOut className="h-3.5 w-3.5" aria-hidden="true" /> End sessions</button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </>
  );
}
