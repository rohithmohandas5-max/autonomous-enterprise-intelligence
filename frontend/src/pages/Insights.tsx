import { useMutation } from "@tanstack/react-query";
import { Fragment, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { useApi } from "../api/hooks";
import { Card, PageHeader, Segmented } from "../components/Card";
import { HBar } from "../components/Charts";
import { DataTable } from "../components/DataTable";
import { Tag } from "../components/Badge";
import { ErrorState, Loading } from "../components/States";
import { fmtDate, fmtInt, fmtMoney, fmtNum, fmtPct, fmtSignedPct, titleCase } from "../lib/format";
import { useFilters } from "../lib/filters";

type Json = any;

export default function Insights() {
  const [tab, setTab] = useState<"rca" | "scenarios">("rca");
  return (
    <div className="space-y-4">
      <PageHeader title="Root cause & scenarios" description="Explain what changed between two periods, and explore hypothetical what-if scenarios."
        actions={<Segmented label="Tool" value={tab} onChange={setTab} options={[{ value: "rca", label: "Root-cause analysis" }, { value: "scenarios", label: "Scenarios" }]} />} />
      {tab === "rca" ? <Rca /> : <Scenarios />}
    </div>
  );
}

function Rca() {
  const { filters } = useFilters();
  const [comparison, setComparison] = useState<"previous_period" | "year_ago">("year_ago");
  const m = useMutation({
    mutationFn: () => api.post<Json>("/rca", {
      start_date: filters.startDate || null, end_date: filters.endDate || null, regions: filters.regions,
      categories: filters.categories, segments: filters.segments, channels: filters.channels, comparison,
    }),
  });
  const r = m.data;
  const dataset = useApi<{ scenario_events?: { id: string; start: string; end: string }[] }>("/dataset");
  const eu = dataset.data?.scenario_events?.find((e) => e.id === "EU_ELECTRONICS_DISRUPTION");
  return (
    <div className="space-y-4">
      <Card title="Why did net sales change?" subtitle="Uses the date range and filters in the bar above (default: last 90 days of data).">
        <div className="flex flex-wrap items-center gap-3">
          <Segmented label="Compare with" value={comparison} onChange={setComparison} options={[{ value: "year_ago", label: "Same period last year" }, { value: "previous_period", label: "Previous period" }]} />
          <button onClick={() => m.mutate()} disabled={m.isPending} className="rounded-md bg-brand px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand/90 disabled:opacity-60">
            {m.isPending ? "Analysing…" : "Run analysis"}
          </button>
          {eu && <span className="text-xs text-ink-3">Tip: set a date range such as {eu.start} → {eu.end} with region Europe (a simulated disruption).</span>}
        </div>
      </Card>
      {m.isPending && <Loading />}
      {m.isError && <ErrorState error={m.error} />}
      {r && (
        <>
          <Card title="Summary" subtitle={`${fmtDate(r.period.start)} – ${fmtDate(r.period.end)} vs ${fmtDate(r.baseline_period.start)} – ${fmtDate(r.baseline_period.end)}`}>
            <ul className="list-disc space-y-1 pl-5 text-sm">{r.summary.map((s: string, i: number) => <li key={i}>{s}</li>)}</ul>
            <p className="mt-3 text-[11px] text-ink-3">{r.notice}</p>
          </Card>
          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Driver metrics">
              <DataTable rows={Object.entries(r.drivers).map(([k, v]: [string, any]) => ({ metric: k, ...v }))} columns={[
                { key: "metric", label: "Metric", render: (x) => titleCase(String(x.metric)) },
                { key: "baseline", label: "Baseline", align: "right", render: (x) => fmtDriver(String(x.metric), x.baseline) },
                { key: "current", label: "Current", align: "right", render: (x) => fmtDriver(String(x.metric), x.current) },
                { key: "change_pct", label: "Change", align: "right", render: (x) => fmtSignedPct(x.change_pct) },
              ]} />
              {r.decomposition.order_volume_effect !== null && (
                <p className="mt-2 text-xs text-ink-2">Decomposition: order volume {fmtMoney(r.decomposition.order_volume_effect)}, average order value {fmtMoney(r.decomposition.aov_effect)}, interaction {fmtMoney(r.decomposition.interaction)}.</p>
              )}
            </Card>
            <Card title="Largest region × category changes" subtitle="Absolute change in net sales">
              <HBar data={r.region_category} label="member" value="delta" fmt={(v) => fmtMoney(v, { compact: true })} diverging />
            </Card>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            {(["region", "category", "channel", "segment"] as const).map((d) => (
              <Card key={d} title={`Contribution by ${d}`}>
                <DataTable rows={r.contributions[d]} columns={contribCols(d)} maxHeight={260} />
              </Card>
            ))}
          </div>
          <Card title="Products with the largest change"><DataTable rows={r.products} columns={contribCols("product")} maxHeight={300} /></Card>
          <Card title={<span className="flex items-center gap-2">Correlated signals <Tag tone="hypothetical">Hypotheses</Tag></span>} subtitle="Signals observed in the same window; they suggest where to look and are not proof of cause">
            {r.signals.length === 0 ? <p className="text-sm text-ink-3">No correlated signals found in inventory, marketing, delivery or anomaly data.</p> : (
              <ul className="space-y-2 text-sm">
                {r.signals.map((s: any, i: number) => (
                  <li key={i} className="rounded-md border border-line p-2"><span className="mr-2 text-[11px] font-semibold uppercase text-ink-3">{s.type}</span>{s.signal}<p className="text-xs text-ink-3">Hypothesis: {s.hypothesis}</p></li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

function fmtDriver(k: string, v: unknown) {
  if (["aov", "first_order_sales", "repeat_order_sales"].includes(k)) return fmtMoney(v);
  if (["discount_rate", "gross_margin", "return_rate"].includes(k)) return fmtPct(v);
  if (k === "units_per_order") return fmtNum(v);
  return fmtInt(v);
}

function contribCols(label: string) {
  return [
    { key: "member", label: titleCase(label) },
    { key: "baseline", label: "Baseline", align: "right" as const, render: (x: any) => fmtMoney(x.baseline) },
    { key: "current", label: "Current", align: "right" as const, render: (x: any) => fmtMoney(x.current) },
    { key: "delta", label: "Change", align: "right" as const, render: (x: any) => fmtMoney(x.delta) },
    { key: "change_pct", label: "%", align: "right" as const, render: (x: any) => fmtSignedPct(x.change_pct) },
    { key: "share_of_total_change", label: "Share of change", align: "right" as const, render: (x: any) => fmtPct(x.share_of_total_change, 0) },
  ];
}

// ------------------------------------------------------------------ scenarios
function Scenarios() {
  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-[#f8cdb3] bg-[#fff1e8] p-3 text-sm text-[#7a3510]">
        <Tag tone="hypothetical">Hypothetical</Tag> <span className="ml-1">Scenario results combine observed baselines with stated assumptions. They are not forecasts and not observed results.</span>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <ScenarioCard title="Price change" endpoint="/scenarios/pricing"
          fields={[{ key: "price_change_pct", label: "Price change", min: -0.3, max: 0.3, step: 0.01, def: 0.05, pct: true },
            { key: "elasticity", label: "Assumed price elasticity", min: -4, max: 0, step: 0.1, def: -1.2 }]}
          render={(r) => <Kv rows={[["Net sales change (12m)", fmtMoney(r.results.net_sales_change)], ["Gross profit change (12m)", fmtMoney(r.results.gross_profit_change)],
            ["Unit volume change", fmtSignedPct(r.results.unit_change_pct)], ["Profit-maximising price change (±50%)", fmtSignedPct(r.results.profit_maximising_price_change_in_range)]]} />} />
        <ScenarioCard title="Marketing spend change" endpoint="/scenarios/marketing"
          fields={[{ key: "spend_change_pct", label: "Paid spend change", min: -0.5, max: 1, step: 0.05, def: 0.2, pct: true }]}
          render={(r) => (
            <>
              <Kv rows={[["Incremental spend (12m)", fmtMoney(r.results.incremental_spend)], ["Incremental new customers", fmtInt(r.results.incremental_new_customers)],
                ["90-day gross profit − extra spend", fmtMoney(r.results.incremental_90d_gross_profit_minus_spend)]]} />
              <DataTable rows={r.by_channel} maxHeight={220} columns={[
                { key: "channel", label: "Channel" },
                { key: "fitted_elasticity", label: "Response b", align: "right", render: (x: any) => fmtNum(x.fitted_elasticity) },
                { key: "r_squared", label: "R²", align: "right", render: (x: any) => fmtNum(x.r_squared) },
                { key: "marginal_cac", label: "Marginal CAC", align: "right", render: (x: any) => fmtMoney(x.marginal_cac) },
              ]} />
            </>
          )} />
        <ScenarioCard title="Demand change vs inventory" endpoint="/scenarios/demand"
          fields={[{ key: "growth_pct", label: "Demand change", min: -0.3, max: 0.6, step: 0.05, def: 0.15, pct: true }]}
          render={(r) => (
            <>
              <Kv rows={[["Forecast net sales (baseline, 90d)", fmtMoney(r.results.baseline_forecast_net_sales)], ["Scenario net sales (90d)", fmtMoney(r.results.scenario_net_sales)],
                ["Products at stock-out risk", fmtInt(r.results.products_at_risk)], ["Sales at risk", fmtMoney(r.results.sales_at_risk)]]} />
              {r.products_at_risk.length > 0 && <DataTable rows={r.products_at_risk} maxHeight={200} columns={[
                { key: "product_name", label: "Product" }, { key: "weeks_of_cover", label: "Weeks cover", align: "right", render: (x: any) => fmtNum(x.weeks_of_cover) },
                { key: "lead_time_weeks", label: "Lead time (wk)", align: "right", render: (x: any) => fmtNum(x.lead_time_weeks) },
                { key: "sales_at_risk", label: "Sales at risk", align: "right", render: (x: any) => fmtMoney(x.sales_at_risk) }]} />}
            </>
          )} />
        <ScenarioCard title="Retention programme" endpoint="/scenarios/retention"
          fields={[{ key: "churn_reduction_pct", label: "Relative churn reduction (high-risk tier)", min: 0.05, max: 0.5, step: 0.05, def: 0.15, pct: true }]}
          render={(r) => <Kv rows={[["Targeted customers", fmtInt(r.results.targeted_customers)], ["Expected churners", fmtInt(r.results.expected_churners)],
            ["Customers retained", fmtInt(r.results.customers_retained)], ["12m revenue protected", fmtMoney(r.results.revenue_protected_12m)]]} />} />
      </div>
    </div>
  );
}

interface Field { key: string; label: string; min: number; max: number; step: number; def: number; pct?: boolean }

function ScenarioCard({ title, endpoint, fields, render }: { title: string; endpoint: string; fields: Field[]; render: (r: Json) => ReactNode }) {
  const [vals, setVals] = useState<Record<string, number>>(Object.fromEntries(fields.map((f) => [f.key, f.def])));
  const m = useMutation({ mutationFn: () => api.post<Json>(endpoint, vals) });
  return (
    <Card title={<span className="flex items-center gap-2">{title} <Tag tone="hypothetical">Hypothetical</Tag></span>}>
      <div className="space-y-3">
        {fields.map((f) => (
          <label key={f.key} className="block text-xs text-ink-2">
            <span className="flex justify-between"><span>{f.label}</span><span className="tabular font-semibold text-ink">{f.pct ? fmtSignedPct(vals[f.key], 0) : fmtNum(vals[f.key])}</span></span>
            <input type="range" min={f.min} max={f.max} step={f.step} value={vals[f.key]} onChange={(e) => setVals({ ...vals, [f.key]: Number(e.target.value) })} className="mt-1 w-full accent-brand" />
          </label>
        ))}
        <button onClick={() => m.mutate()} disabled={m.isPending} className="rounded-md bg-brand px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-60">{m.isPending ? "Calculating…" : "Run scenario"}</button>
        {m.isError && <ErrorState error={m.error} />}
        {m.data && (
          <div className="space-y-2">
            {render(m.data)}
            <details className="text-xs text-ink-3"><summary className="cursor-pointer font-medium">Assumptions</summary>
              <ul className="mt-1 list-disc space-y-0.5 pl-5">{m.data.assumptions.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul></details>
          </div>
        )}
      </div>
    </Card>
  );
}

function Kv({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="tabular grid grid-cols-2 gap-x-3 gap-y-1 rounded-md bg-canvas p-3 text-xs">
      {rows.map(([k, v]) => <Fragment key={k}><dt className="text-ink-2">{k}</dt><dd className="text-right font-semibold">{v}</dd></Fragment>)}
    </dl>
  );
}
