import { lazy, Suspense } from "react";
import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Loading } from "./components/States";
import { FilterProvider } from "./lib/filters";
import { useAuth, type Role } from "./lib/auth";
import Login from "./pages/Login";

const Overview = lazy(() => import("./pages/Overview"));
const Sales = lazy(() => import("./pages/Sales"));
const Customers = lazy(() => import("./pages/Customers"));
const Products = lazy(() => import("./pages/Products"));
const Marketing = lazy(() => import("./pages/Marketing"));
const Operations = lazy(() => import("./pages/Operations"));
const Forecasts = lazy(() => import("./pages/Forecasts"));
const Churn = lazy(() => import("./pages/Churn"));
const Anomalies = lazy(() => import("./pages/Anomalies"));
const Insights = lazy(() => import("./pages/Insights"));
const Analyst = lazy(() => import("./pages/Analyst"));
const DataQuality = lazy(() => import("./pages/DataQuality"));
const Reports = lazy(() => import("./pages/Reports"));
const Admin = lazy(() => import("./pages/Admin"));
const Account = lazy(() => import("./pages/Account"));
const AccountSetup = lazy(() => import("./pages/Account").then((m) => ({ default: m.AccountSetup })));

/** Signed-in users only; an expired password allows only the account page. */
function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const loc = useLocation();
  if (loading) return <Loading label="Checking your session…" />;
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />;
  if (user.password_change_required && loc.pathname !== "/account") return <Navigate to="/account" replace />;
  return <>{children}</>;
}

function RequireRole({ role, children }: { role: Role; children: ReactNode }) {
  const { can } = useAuth();
  if (!can(role))
    return <p role="alert" className="rounded-lg border border-line bg-white p-4 text-sm text-ink-2">This page needs the <strong>{role}</strong> role. Ask an administrator if you need access.</p>;
  return <>{children}</>;
}

function NotFound() {
  return <p className="text-sm text-ink-2">Page not found.</p>;
}

export default function App() {
  return (
    <FilterProvider>
      <Suspense fallback={<Loading />}>
        <Routes>
          <Route path="login" element={<Login />} />
          <Route path="account/setup" element={<AccountSetup />} />
          <Route element={<RequireAuth><Layout /></RequireAuth>}>
            <Route index element={<Overview />} />
            <Route path="sales" element={<Sales />} />
            <Route path="customers" element={<Customers />} />
            <Route path="products" element={<Products />} />
            <Route path="marketing" element={<Marketing />} />
            <Route path="operations" element={<Operations />} />
            <Route path="forecasts" element={<Forecasts />} />
            <Route path="churn" element={<Churn />} />
            <Route path="anomalies" element={<Anomalies />} />
            <Route path="insights" element={<Insights />} />
            <Route path="analyst" element={<RequireRole role="analyst"><Analyst /></RequireRole>} />
            <Route path="data-quality" element={<DataQuality />} />
            <Route path="reports" element={<Reports />} />
            <Route path="admin" element={<RequireRole role="admin"><Admin /></RequireRole>} />
            <Route path="account" element={<Account />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </Suspense>
    </FilterProvider>
  );
}
