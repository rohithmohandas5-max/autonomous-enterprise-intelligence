import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { ApiError } from "../api/client";
import { Tag } from "../components/Badge";
import { useAuth } from "../lib/auth";

export function AuthShell({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-full items-center justify-center bg-canvas p-6">
      <div className="w-full max-w-sm rounded-xl border border-line bg-white p-6 shadow-sm">
        <p className="text-sm font-semibold">Enterprise Intelligence</p>
        <p className="mb-4 text-[11px] text-ink-3">Analytics &amp; decision platform · <Tag tone="synthetic">Synthetic data</Tag></p>
        <h1 className="mb-4 text-lg font-semibold">{title}</h1>
        {children}
      </div>
    </div>
  );
}

export const inputClass = "mt-1 w-full rounded-md border border-line px-3 py-2 text-sm focus:border-brand focus:outline-none";

export default function Login() {
  const { user, login, unreachable } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const from = (loc.state as { from?: string } | null)?.from ?? "/";

  if (user) return <Navigate to={user.password_change_required ? "/account" : from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const u = await login(email, password);
      nav(u.password_change_required ? "/account" : from, { replace: true });
    } catch (err) {
      setPassword("");
      setError(err instanceof ApiError && err.status === 429
        ? "Too many sign-in attempts. Wait a minute and try again."
        : err instanceof ApiError ? err.message : "Sign-in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Sign in">
      {unreachable && <p role="alert" className="mb-3 rounded-md bg-warning/10 p-2 text-xs">The API cannot be reached. Check that the backend is running.</p>}
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-xs font-medium text-ink-2">E-mail
          <input className={inputClass} type="email" autoComplete="username" required value={email}
            onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="block text-xs font-medium text-ink-2">Password
          <input className={inputClass} type="password" autoComplete="current-password" required value={password}
            onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && <p role="alert" className="text-xs text-critical">{error}</p>}
        <button type="submit" disabled={busy}
          className="w-full rounded-md bg-brand px-3 py-2 text-sm font-medium text-white disabled:opacity-60">
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
      <p className="mt-4 text-[11px] text-ink-3">Accounts are created by an administrator. Forgot your password? Ask an administrator for a one-time reset link.</p>
    </AuthShell>
  );
}
