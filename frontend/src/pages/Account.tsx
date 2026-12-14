import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import { useAuth } from "../lib/auth";
import { AuthShell, inputClass } from "./Login";

interface Policy { min_length: number; max_length: number; max_age_days: number | null }

function usePolicy() {
  return useQuery({ queryKey: ["auth-policy"], queryFn: () => api.get<Policy>("/auth/policy"), staleTime: Infinity });
}

function NewPasswordFields({ value, onChange, confirm, onConfirm }: {
  value: string; onChange: (v: string) => void; confirm: string; onConfirm: (v: string) => void;
}) {
  const policy = usePolicy();
  return (
    <>
      <label className="block text-xs font-medium text-ink-2">New password
        <input className={inputClass} type="password" autoComplete="new-password" required value={value}
          minLength={policy.data?.min_length} maxLength={policy.data?.max_length} onChange={(e) => onChange(e.target.value)} />
      </label>
      <label className="block text-xs font-medium text-ink-2">Repeat new password
        <input className={inputClass} type="password" autoComplete="new-password" required value={confirm}
          onChange={(e) => onConfirm(e.target.value)} />
      </label>
      <p className="text-[11px] text-ink-3">At least {policy.data?.min_length ?? 12} characters. A passphrase of several words works well; common passwords are refused.</p>
    </>
  );
}

/** One-time invitation / reset link: /account/setup#purpose=invite&token=… (the token never reaches server logs). */
export function AccountSetup() {
  const nav = useNavigate();
  const [token, setToken] = useState<string | null>(null);
  const [purpose, setPurpose] = useState("invite");
  const [pw, setPw] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.slice(1));
    setToken(params.get("token"));
    setPurpose(params.get("purpose") ?? "invite");
    // Remove the token from the address bar and history.
    window.history.replaceState(null, "", window.location.pathname);
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (pw !== confirm) return setError("The passwords do not match.");
    try {
      const r = await api.post<{ email: string }>("/auth/account-token", { token, new_password: pw });
      setDone(r.email);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not set the password.");
    }
  }

  if (done)
    return (
      <AuthShell title="Password set">
        <p className="text-sm">The password for <strong>{done}</strong> is set. Sign in to continue.</p>
        <button className="mt-4 w-full rounded-md bg-brand px-3 py-2 text-sm font-medium text-white" onClick={() => nav("/login")}>Go to sign-in</button>
      </AuthShell>
    );
  return (
    <AuthShell title={purpose === "reset" ? "Reset your password" : "Set up your account"}>
      {!token ? (
        <p role="alert" className="text-sm text-critical">This link is incomplete. Open the full link you received, or ask an administrator for a new one.</p>
      ) : (
        <form onSubmit={submit} className="space-y-3">
          <NewPasswordFields value={pw} onChange={setPw} confirm={confirm} onConfirm={setConfirm} />
          {error && <p role="alert" className="text-xs text-critical">{error}</p>}
          <button type="submit" className="w-full rounded-md bg-brand px-3 py-2 text-sm font-medium text-white">Set password</button>
        </form>
      )}
      <p className="mt-4 text-[11px] text-ink-3"><Link className="underline" to="/login">Back to sign-in</Link></p>
    </AuthShell>
  );
}

/** Signed-in user's account: change password (required when it has expired). */
export default function Account() {
  const { user, refresh, logout } = useAuth();
  const [current, setCurrent] = useState("");
  const [pw, setPw] = useState("");
  const [confirm, setConfirm] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    if (pw !== confirm) return setMsg({ ok: false, text: "The new passwords do not match." });
    try {
      await api.post("/auth/password", { current_password: current, new_password: pw });
      setCurrent(""); setPw(""); setConfirm("");
      setMsg({ ok: true, text: "Password changed. Your other sessions were signed out." });
      await refresh();
    } catch (err) {
      setMsg({ ok: false, text: err instanceof ApiError ? err.message : "Could not change the password." });
    }
  }

  const form = (
    <form onSubmit={submit} className="max-w-sm space-y-3">
      <label className="block text-xs font-medium text-ink-2">Current password
        <input className={inputClass} type="password" autoComplete="current-password" required value={current}
          onChange={(e) => setCurrent(e.target.value)} />
      </label>
      <NewPasswordFields value={pw} onChange={setPw} confirm={confirm} onConfirm={setConfirm} />
      {msg && <p role={msg.ok ? "status" : "alert"} className={msg.ok ? "text-xs text-good" : "text-xs text-critical"}>{msg.text}</p>}
      <button type="submit" className="rounded-md bg-brand px-3 py-2 text-sm font-medium text-white">Change password</button>
    </form>
  );

  if (user?.password_change_required)
    return (
      <AuthShell title="Change your password">
        <p className="mb-3 text-xs text-ink-2">Your password has expired. Choose a new one to continue.</p>
        {form}
        <button className="mt-3 text-[11px] underline" onClick={() => logout()}>Sign out</button>
      </AuthShell>
    );
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Account</h1>
      <p className="text-sm text-ink-2">{user?.email} · role <strong>{user?.role}</strong></p>
      <section className="rounded-lg border border-line bg-white p-4">
        <h2 className="mb-3 text-sm font-semibold">Change password</h2>
        {form}
      </section>
    </div>
  );
}
