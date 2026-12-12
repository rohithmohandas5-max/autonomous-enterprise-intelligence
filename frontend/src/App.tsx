import { lazy, Suspense } from "react";
import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Loading } from "./components/States";
import { FilterProvider } from "./lib/filters";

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

function NotFound() {
  return <p className="text-sm text-ink-2">Page not found.</p>;
}

export default function App() {
  return (
    <FilterProvider>
      <Suspense fallback={<Loading />}>
        <Routes>
          <Route element={<Layout />}>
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
            <Route path="analyst" element={<Analyst />} />
            <Route path="data-quality" element={<DataQuality />} />
            <Route path="reports" element={<Reports />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </Suspense>
    </FilterProvider>
  );
}
