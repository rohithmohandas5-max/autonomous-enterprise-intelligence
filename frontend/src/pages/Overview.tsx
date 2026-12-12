import { Link, useLocation } from "react-router-dom";
import { useFiltered, useApi } from "../api/hooks";
import type { AnomalyResponse, BreakdownResponse, ForecastResponse, KpiResponse, TimeseriesResponse } from "../api/types";
import { Card, PageHeader } from "../components/Card";
import { ChartOrTable, HBar, TimeChart } from "../components/Charts";
import { KpiTile } from "../components/KpiTile";
import { Async } from "../components/States";
import { Badge, Tag } from "../components/Badge";
import { fmtDate, fmtMoney, fmtMonth, fmtPct, fmtSignedPct } from "../lib/format";
import { useFilters } from "../lib/filters";

const HEADLINE = ["net_sales", "gross_margin", "orders", "average_order_value", "active_customers", "new_customers",
  "customer_retention_rate", "on_time_delivery_rate"];

export default function Overview() {
  const { filters, update } = useFilters();
  const loc = useLocation();
  const kpis = useFiltered<KpiResponse>("/kpis", { ids: HEADLINE });
  const trend = useFiltered<TimeseriesResponse>("/analytics/timeseries", { metric: "net_sales", grain: "month" },
    { filters: { ...filters, startDate: "", endDate: "" } });
  const regions = useFiltered<BreakdownResponse>("/analytics/breakdown", { dimension: "region" });
  const cats = useFiltered<BreakdownResponse>("/analytics/breakdown", { dimension: "category" });
  const anomalies = useApi<AnomalyResponse>("/anomalies", { min_severity: "high", limit: 6 });
  const fc = useApi<ForecastResponse>("/forecasts");

  return (
    <div className="space-y-4">
      <PageHeader title="Executive overview"
        description={kpis.data ? `${fmtDate(kpis.data.period.start)} to ${fmtDate(kpis.data.period.end)}, compared with ${fmtDate(kpis.data.comparison_period.start)} to ${fmtDate(kpis.data.comparison_period.end)}.` : "Headline performance for the selected period."} />
      <Async q={kpis} height={110}>
        {(d) => (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {HEADLINE.map((id) => d.kpis.find((k) => k.id === id)).filter(Boolean).map((k) => <KpiTile key={k!.id} kpi={k!} />)}
          </div>
        )}
      </Async>
      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2" title="Net sales by month" subtitle="Full history for the current region/category/segment/channel filters">
          <Async q={trend} empty={(d) => d.points.length === 0}>
            {(d) => (
              <>
                <ChartOrTable rows={d.points} filename="net_sales_monthly.csv"
                  columns={[{ key: "period", label: "Month" }, { key: "value", label: "Net sales", align: "right", render: (r) => fmtMoney(r.value) }]}
                  chart={<TimeChart data={d.points} x="period" xFmt={fmtMonth} series={[{ key: "value", label: "Net sales" }]} tooltipFmt={(v) => fmtMoney(v)} />} />
                {d.partial_last_period && <p className="mt-1 text-[11px] text-ink-3">The final month is incomplete.</p>}
              </>
            )}
          </Async>
        </Card>
        <Card title={<span className="flex items-center gap-2">Next 90 days <Tag tone="prediction">Prediction</Tag></span>} subtitle="Selected forecasting model, company level">
          <Async q={fc}>
            {(d) => !d.available ? <p className="text-sm text-ink-3">{d.message}</p> : (
              <div className="space-y-2 text-sm">
                <p className="tabular text-2xl font-semibold">{fmtMoney(d.forecast!.reduce((a, p) => a + p.predicted, 0), { compact: true })}</p>
                <p className="text-xs text-ink-3">Predicted net sales {fmtDate(d.forecast![0].forecast_date)} – {fmtDate(d.forecast![d.forecast!.length - 1].forecast_date)}</p>
                <ul className="space-y-1 text-xs">
                  {d.forecast_monthly!.map((m) => <li key={m.month} className="tabular flex justify-between"><span>{m.month}</span><span>{fmtMoney(m.predicted)}</span></li>)}
                </ul>
                <p className="text-xs text-ink-3">Model <b>{d.model}</b>; backtest MAPE {fmtPct(d.metrics?.mean_mape)}. <Link className="text-brand hover:underline" to={{ pathname: "/forecasts", search: loc.search }}>Details →</Link></p>
              </div>
            )}
          </Async>
        </Card>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Net sales by region" subtitle="Click a bar to filter the dashboard to that region">
          <Async q={regions} empty={(d) => d.rows.length === 0}>
            {(d) => <ChartOrTable rows={d.rows} filename="regions.csv" columns={breakdownCols("Region")}
              chart={<HBar data={d.rows} label="member" value="value" fmt={(v) => fmtMoney(v, { compact: true })} onSelect={(r) => update({ regions: [r] })} />} />}
          </Async>
        </Card>
        <Card title="Net sales by category" subtitle="Click a bar to filter to that category">
          <Async q={cats} empty={(d) => d.rows.length === 0}>
            {(d) => <ChartOrTable rows={d.rows} filename="categories.csv" columns={breakdownCols("Category")}
              chart={<HBar data={d.rows} label="member" value="value" fmt={(v) => fmtMoney(v, { compact: true })} onSelect={(c) => update({ categories: [c] })} />} />}
          </Async>
        </Card>
      </div>
      <Card title="Recent high-severity anomalies" subtitle="Seasonality-adjusted detection; explanations are hypotheses"
        actions={<Link className="text-xs text-brand hover:underline" to={{ pathname: "/anomalies", search: loc.search }}>All anomalies →</Link>}>
        <Async q={anomalies}>
          {(d) => !d.available ? <p className="text-sm text-ink-3">{d.message}</p> : (
            <ul className="divide-y divide-line">
              {d.anomalies!.slice(0, 6).map((a) => (
                <li key={a.anomaly_id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                  <Badge value={a.severity} />
                  <span className="font-medium">{a.metric.replace(/_/g, " ")}</span>
                  <span className="text-ink-2">{a.dimension === "overall" ? "company-wide" : a.dimension_value}</span>
                  <span className="text-xs text-ink-3">{fmtDate(a.period_start)}{a.period_end !== a.period_start ? ` → ${fmtDate(a.period_end)}` : ""}</span>
                  <span className="ml-auto text-xs text-ink-2">{a.direction}</span>
                </li>
              ))}
            </ul>
          )}
        </Async>
      </Card>
    </div>
  );
}

export function breakdownCols(label: string) {
  return [
    { key: "member", label },
    { key: "value", label: "Value", align: "right" as const, render: (r: Record<string, unknown>) => fmtMoney(r.value) },
    { key: "change", label: "vs prev.", align: "right" as const, render: (r: Record<string, unknown>) => fmtSignedPct(r.change) },
    { key: "share_of_net_sales", label: "Share", align: "right" as const, render: (r: Record<string, unknown>) => fmtPct(r.share_of_net_sales) },
    { key: "gross_margin", label: "Margin", align: "right" as const, render: (r: Record<string, unknown>) => fmtPct(r.gross_margin) },
    { key: "orders", label: "Orders", align: "right" as const },
  ];
}
