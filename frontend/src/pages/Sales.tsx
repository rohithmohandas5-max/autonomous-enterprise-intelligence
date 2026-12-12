import { useState } from "react";
import { useFiltered } from "../api/hooks";
import type { BreakdownResponse, KpiResponse, TimeseriesResponse } from "../api/types";
import { Card, LinkButton, PageHeader, Segmented, Select } from "../components/Card";
import { ChartOrTable, HBar, TimeChart } from "../components/Charts";
import { DataTable } from "../components/DataTable";
import { KpiTile } from "../components/KpiTile";
import { Async } from "../components/States";
import { downloadUrl, filterParams, qs } from "../api/client";
import { fmtDate, fmtMoney, fmtMonth, fmtNum, fmtPct, fmtSignedPct } from "../lib/format";
import { useFilters } from "../lib/filters";

const METRICS = [
  { value: "net_sales", label: "Net sales", kind: "money" },
  { value: "gross_profit", label: "Gross profit", kind: "money" },
  { value: "net_revenue", label: "Net revenue (after refunds)", kind: "money" },
  { value: "orders", label: "Orders", kind: "count" },
  { value: "units", label: "Units", kind: "count" },
  { value: "average_order_value", label: "Average order value", kind: "money" },
  { value: "gross_margin", label: "Gross margin", kind: "pct" },
  { value: "return_rate", label: "Return rate (units)", kind: "pct" },
  { value: "active_customers", label: "Active customers", kind: "count" },
];
const DIMS = ["region", "country", "category", "brand", "product", "channel", "segment"];
const FINANCIAL = ["gross_sales", "discounts", "net_sales", "refunds", "net_revenue", "cogs", "gross_profit", "gross_margin", "average_order_value", "return_rate"];

export default function Sales() {
  const { filters, update } = useFilters();
  const [metric, setMetric] = useState("net_sales");
  const [grain, setGrain] = useState<"day" | "week" | "month" | "quarter">("month");
  const [dim, setDim] = useState("region");
  const m = METRICS.find((x) => x.value === metric)!;
  const fmt = (v: unknown) => (m.kind === "money" ? fmtMoney(v, { compact: true }) : m.kind === "pct" ? fmtPct(v) : fmtNum(v));
  const kpis = useFiltered<KpiResponse>("/kpis", { ids: FINANCIAL });
  const ts = useFiltered<TimeseriesResponse>("/analytics/timeseries", { metric, grain });
  const bd = useFiltered<BreakdownResponse>("/analytics/breakdown", { dimension: dim, metric, limit: 30 });
  const drill = (member: string) => {
    if (dim === "region") update({ regions: [member] });
    else if (dim === "category") update({ categories: [member] });
    else if (dim === "segment") update({ segments: [member] });
    else if (dim === "channel") update({ channels: [member] });
  };
  const drillable = ["region", "category", "segment"].includes(dim);

  return (
    <div className="space-y-4">
      <PageHeader title="Sales & revenue" description="Financial KPIs, trends and drill-down by any dimension. Net sales exclude tax and shipping; cancelled orders are excluded." />
      <Async q={kpis} height={110}>
        {(d) => <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">{d.kpis.map((k) => <KpiTile key={k.id} kpi={k} />)}</div>}
      </Async>
      <Card title="Trend" subtitle={ts.data ? `${fmtDate(ts.data.period.start)} to ${fmtDate(ts.data.period.end)}` : undefined}
        actions={<>
          <Select label="Metric" value={metric} onChange={setMetric} options={METRICS} />
          <Segmented label="Time grain" value={grain} onChange={setGrain} options={[{ value: "day", label: "Day" }, { value: "week", label: "Week" }, { value: "month", label: "Month" }, { value: "quarter", label: "Quarter" }]} />
          <LinkButton href={downloadUrl("/export/timeseries.csv" + qs({ ...filterParams(filters), metric, grain }))}>CSV</LinkButton>
        </>}>
        <Async q={ts} empty={(d) => d.points.length === 0}>
          {(d) => (
            <>
              <ChartOrTable rows={d.points} filename={`${metric}_${grain}.csv`}
                columns={[{ key: "period", label: "Period" }, { key: "value", label: m.label, align: "right", render: (r) => fmt(r.value) }]}
                chart={<TimeChart data={d.points} x="period" xFmt={grain === "month" || grain === "quarter" ? fmtMonth : fmtDate} yFmt={fmt}
                  series={[{ key: "value", label: m.label }]} height={300} />} />
              {d.partial_last_period && <p className="mt-1 text-[11px] text-ink-3">The final period is incomplete.</p>}
            </>
          )}
        </Async>
      </Card>
      <Card title={`${m.label} by ${dim}`} subtitle={bd.data ? `${fmtDate(bd.data.period.start)} – ${fmtDate(bd.data.period.end)} vs ${fmtDate(bd.data.comparison_period.start)} – ${fmtDate(bd.data.comparison_period.end)}${drillable ? " · click a bar to drill down" : ""}` : undefined}
        actions={<Select label="Dimension" value={dim} onChange={setDim} options={DIMS.map((d) => ({ value: d, label: d }))} />}>
        <Async q={bd} empty={(d) => d.rows.length === 0}>
          {(d) => (
            <div className="grid gap-4 lg:grid-cols-2">
              <HBar data={d.rows.slice(0, 15)} label="member" value="value" fmt={fmt} onSelect={drillable ? drill : undefined} />
              <DataTable rows={d.rows} filename={`${metric}_by_${dim}.csv`} maxHeight={420} columns={[
                { key: "member", label: dim },
                { key: "value", label: m.label, align: "right", render: (r) => fmt(r.value) },
                { key: "previous_value", label: "Previous", align: "right", render: (r) => fmt(r.previous_value) },
                { key: "change", label: "Change", align: "right", render: (r) => fmtSignedPct(r.change) },
                { key: "share_of_net_sales", label: "Share of sales", align: "right", render: (r) => fmtPct(r.share_of_net_sales) },
                { key: "gross_margin", label: "Margin", align: "right", render: (r) => fmtPct(r.gross_margin) },
              ]} />
            </div>
          )}
        </Async>
      </Card>
    </div>
  );
}
