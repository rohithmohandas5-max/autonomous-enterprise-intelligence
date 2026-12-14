import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import { Card, PageHeader } from "../components/Card";
import { Badge } from "../components/Badge";
import { Async } from "../components/States";
import { fmtDate } from "../lib/format";
import { useAuth, type Role } from "../lib/auth";

interface AdminUser {
  id: number;
  email: string;
  display_name: string | null;
  role: Role;
  is_active: boolean;
  has_password: boolean;
  locked: boolean | null;
  last_login_at: string | null;
}

interface AuditRow {
  id: number;
  created_at: string;
  actor_email: string | null;
  action: string;
  outcome: string;
  target: string | null;
  ip: string | null;
}

const ROLES: Role[] = ["viewer", "analyst", "admin"];

/** A one-time link shown once, with a copy button. */
function OneTimeLink({ label, url, onClose }: { label: string; url: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div role="status" className="rounded-md border border-brand/30 bg-brand-soft p-3 text-xs">
      <p className="font-medium">{label}</p>
      <p className="mt-1 text-ink-2">Shown only once. Send it to the user over a trusted channel; it can be used one time.</p>
      <code className="mt-2 block break-all rounded bg-white p-2">{url}</code>
      <div className="mt-2 flex gap-2">
        <button className="rounded border border-line bg-white px-2 py-1" onClick={async () => {
          await navigator.clipboard?.writeText(url);
          setCopied(true);
        }}>{copied ? "Copied" : "Copy link"}</button>
        <button className="rounded border border-line bg-white px-2 py-1" onClick={onClose}>Done</button>
      </div>
    </div>
  );
}

export default function Admin() {
  const qc = useQueryClient();
  const { user: me } = useAuth();
  const users = useQuery({ queryKey: ["admin-users"], queryFn: () => api.get<AdminUser[]>("/admin/users") });
  const audit = useQuery({ queryKey: ["admin-audit"], queryFn: () => api.get<AuditRow[]>("/admin/audit?limit=100") });
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [link, setLink] = useState<{ label: string; url: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["admin-users"] });
    qc.invalidateQueries({ queryKey: ["admin-audit"] });
  };
  const onError = (e: unknown) => setError(e instanceof ApiError ? e.message : "The action failed.");

  const create = useMutation({
    mutationFn: () => api.post<{ email: string; invite_url: string }>("/admin/users", { email, role, display_name: name || null }),
    onSuccess: (r) => {
      setLink({ label: `Invitation link for ${r.email}`, url: r.invite_url });
      setEmail(""); setName(""); setError(null);
      refresh();
    },
    onError,
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<Pick<AdminUser, "role" | "is_active">> }) =>
      api.patch(`/admin/users/${id}`, body),
    onSuccess: () => { setError(null); refresh(); },
    onError,
  });
  const reset = useMutation({
    mutationFn: (id: number) => api.post<{ email: string; url: string }>(`/admin/users/${id}/reset`, {}),
    onSuccess: (r) => { setLink({ label: `One-time link for ${r.email}`, url: r.url }); refresh(); },
    onError,
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
  }

  return (
    <div className="space-y-4">
      <PageHeader title="Administration" description="Accounts, roles and the audit log. There is no self-registration: accounts are created here and activated with a one-time link." />
      {error && <p role="alert" className="rounded-md border border-critical/30 bg-critical/5 p-2 text-sm text-critical">{error}</p>}
      {link && <OneTimeLink label={link.label} url={link.url} onClose={() => setLink(null)} />}
      <Card title="Invite a user" subtitle="Viewer: dashboards, root cause and scenarios. Analyst: also the AI analyst, SQL workbench and report generation. Admin: also accounts, audit log and pipeline runs.">
        <form onSubmit={submit} className="flex flex-wrap items-end gap-2 text-xs">
          <label className="font-medium text-ink-2">E-mail
            <input className="mt-1 block rounded-md border border-line px-2 py-1.5 text-sm" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="font-medium text-ink-2">Name (optional)
            <input className="mt-1 block rounded-md border border-line px-2 py-1.5 text-sm" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="font-medium text-ink-2">Role
            <select className="mt-1 block rounded-md border border-line px-2 py-1.5 text-sm" value={role} onChange={(e) => setRole(e.target.value as Role)}>
              {ROLES.map((r) => <option key={r}>{r}</option>)}
            </select>
          </label>
          <button type="submit" disabled={create.isPending} className="rounded-md bg-brand px-3 py-2 text-sm font-medium text-white disabled:opacity-60">Create invitation</button>
        </form>
      </Card>
      <Card title="Accounts">
        <Async q={users}>
          {(rows) => (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-ink-3"><tr><th className="p-2">E-mail</th><th className="p-2">Role</th><th className="p-2">State</th><th className="p-2">Last sign-in</th><th className="p-2">Actions</th></tr></thead>
                <tbody>
                  {rows.map((u) => {
                    const self = u.id === me?.id;
                    return (
                      <tr key={u.id} className="border-t border-line">
                        <td className="p-2">{u.email}{u.display_name ? <span className="text-ink-3"> · {u.display_name}</span> : null}</td>
                        <td className="p-2">
                          <select aria-label={`Role of ${u.email}`} disabled={self} value={u.role} className="rounded border border-line px-1 py-0.5"
                            onChange={(e) => update.mutate({ id: u.id, body: { role: e.target.value as Role } })}>
                            {ROLES.map((r) => <option key={r}>{r}</option>)}
                          </select>
                        </td>
                        <td className="p-2">
                          <Badge value={!u.is_active ? "disabled" : u.locked ? "locked" : u.has_password ? "active" : "invited"}
                            tone={!u.is_active ? "fail" : u.locked ? "warn" : u.has_password ? "pass" : "low"} />
                        </td>
                        <td className="p-2">{u.last_login_at ? fmtDate(u.last_login_at) : "—"}</td>
                        <td className="space-x-2 p-2">
                          <button className="underline" onClick={() => reset.mutate(u.id)}>{u.has_password ? "Reset link" : "New invitation"}</button>
                          {!self && (
                            <button className="underline" onClick={() => update.mutate({ id: u.id, body: { is_active: !u.is_active } })}>
                              {u.is_active ? "Disable" : "Enable"}
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Async>
      </Card>
      <Card title="Audit log" subtitle="Latest 100 security-relevant events (sign-ins, account changes, pipeline runs).">
        <Async q={audit}>
          {(rows) => (
            <div className="max-h-96 overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-ink-3"><tr><th className="p-2">Time</th><th className="p-2">Actor</th><th className="p-2">Action</th><th className="p-2">Outcome</th><th className="p-2">Target</th><th className="p-2">IP</th></tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id} className="border-t border-line">
                      <td className="p-2 whitespace-nowrap">{new Date(r.created_at).toLocaleString()}</td>
                      <td className="p-2">{r.actor_email ?? "—"}</td>
                      <td className="p-2">{r.action}</td>
                      <td className="p-2"><Badge value={r.outcome} tone={r.outcome === "success" ? "pass" : "fail"} /></td>
                      <td className="p-2">{r.target ?? ""}</td>
                      <td className="p-2">{r.ip ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Async>
      </Card>
    </div>
  );
}
