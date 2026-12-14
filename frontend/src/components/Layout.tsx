import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import clsx from "clsx";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { FilterBar } from "./FilterBar";
import { Tag } from "./Badge";
import { useAuth, type Role } from "../lib/auth";

export const NAV: { to: string; label: string; icon: string; filters: boolean; role?: Role }[] = [
  { to: "/", label: "Executive overview", icon: "◧", filters: true },
  { to: "/sales", label: "Sales & revenue", icon: "▤", filters: true },
  { to: "/customers", label: "Customers & retention", icon: "◉", filters: true },
  { to: "/products", label: "Products", icon: "▦", filters: false },
  { to: "/marketing", label: "Marketing", icon: "◎", filters: true },
  { to: "/operations", label: "Operations & inventory", icon: "▣", filters: true },
  { to: "/forecasts", label: "Forecasts", icon: "↗", filters: false },
  { to: "/churn", label: "Churn risk", icon: "◔", filters: false },
  { to: "/anomalies", label: "Anomalies", icon: "⚑", filters: false },
  { to: "/insights", label: "Root cause & scenarios", icon: "⌘", filters: true },
  { to: "/analyst", label: "AI analyst & SQL", icon: "✦", filters: false, role: "analyst" },
  { to: "/data-quality", label: "Data quality", icon: "✓", filters: false },
  { to: "/reports", label: "Reports & exports", icon: "⎙", filters: true },
  { to: "/admin", label: "Administration", icon: "⚙", filters: false, role: "admin" },
];

export interface Health {
  status: "ok" | "degraded" | "unavailable";
  reasons: string[];
  database: string;
  warehouse_ready: boolean;
  ai_analyst_configured?: boolean;
  last_pipeline_run?: { status: string } | null;
}

/** Banner text for a non-ok health state; null when nothing needs saying. */
export function healthBanner(h: Health | undefined, unreachable: boolean): string | null {
  if (unreachable) return "The API cannot be reached. Start the backend (see docs/DEPLOYMENT.md); data on this page may be missing or stale.";
  if (!h) return null;
  if (h.reasons.includes("database_unreachable"))
    return "The API is running but cannot reach PostgreSQL. Start the database server; the warehouse itself is not affected. This message clears automatically.";
  if (h.reasons.includes("warehouse_not_built"))
    return "The warehouse has not been built yet. Run python scripts/run_pipeline.py (or start the Docker stack) to load data.";
  if (h.reasons.includes("warehouse_empty")) return "The warehouse tables exist but hold no data. Run python scripts/run_pipeline.py to load it.";
  if (h.reasons.includes("pipeline_running")) return "A pipeline run is in progress; figures will update when it finishes.";
  if (h.reasons.includes("last_pipeline_run_failed"))
    return "The last pipeline run failed. The figures shown come from the previous successful build; see Data quality for details.";
  return null;
}

export function Layout() {
  const loc = useLocation();
  const { user, can, logout } = useAuth();
  const nav = NAV.filter((n) => !n.role || can(n.role));
  // Polled so the indicator recovers on its own (e.g. after the database is restarted). Never calls the AI model.
  const health = useQuery({ queryKey: ["/health"], queryFn: () => api.get<Health>("/health"), refetchInterval: 30_000 });
  const banner = healthBanner(health.data, health.isError && !health.data);
  const current = NAV.find((n) => n.to === loc.pathname) ?? { ...NAV[0], filters: false };
  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-line bg-white md:flex">
        <div className="border-b border-line px-4 py-4">
          <p className="text-sm font-semibold leading-tight">Enterprise Intelligence</p>
          <p className="text-[11px] text-ink-3">Analytics &amp; decision platform</p>
        </div>
        <nav className="flex-1 overflow-y-auto p-2" aria-label="Main">
          {nav.map((n) => (
            <NavLink key={n.to} to={{ pathname: n.to, search: loc.search }} end={n.to === "/"}
              className={({ isActive }) => clsx("mb-0.5 flex items-center gap-2.5 rounded-md px-3 py-2 text-[13px]",
                isActive ? "bg-brand-soft font-medium text-brand" : "text-ink-2 hover:bg-canvas")}>
              <span aria-hidden className="w-4 text-center">{n.icon}</span>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-line p-3 text-[11px] text-ink-3">
          <p className="flex items-center gap-1.5">
            <span className={clsx("inline-block h-2 w-2 rounded-full", health.data?.status === "ok" ? "bg-good" : health.isError || health.data?.status === "unavailable" ? "bg-critical" : "bg-warning")} aria-hidden />
            API {health.data ? health.data.status : health.isError ? "unreachable" : "…"}
          </p>
          <p className="mt-0.5">AI analyst: {health.data ? (health.data.ai_analyst_configured ? "configured" : "not configured") : "…"}</p>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 border-b border-line bg-white/95 px-5 py-2.5 backdrop-blur">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <select className="rounded-md border border-line px-2 py-1 text-xs md:hidden" value={current.to} aria-label="Navigate"
                onChange={(e) => (window.location.href = e.target.value + loc.search)}>
                {nav.map((n) => <option key={n.to} value={n.to}>{n.label}</option>)}
              </select>
              <Tag tone="synthetic">Synthetic data</Tag>
              <span className="hidden text-[11px] text-ink-3 lg:inline">Simulated business records for demonstration — not a real company.</span>
            </div>
            {user && (
              <div className="flex items-center gap-3 text-xs text-ink-2">
                <Link to="/account" className="hover:underline" title="Account and password">
                  {user.display_name || user.email} <span className="text-ink-3">· {user.role}</span>
                </Link>
                <button onClick={() => logout()} className="rounded-md border border-line px-2 py-1 hover:bg-canvas">Sign out</button>
              </div>
            )}
          </div>
          {current.filters && <div className="mt-2"><FilterBar /></div>}
        </header>
        <main className="flex-1 overflow-y-auto p-5">
          {banner && (
            <div role="alert" className="mb-4 rounded-lg border border-warning/50 bg-warning/10 p-3 text-sm">{banner}</div>
          )}
          <Outlet />
        </main>
      </div>
    </div>
  );
}
