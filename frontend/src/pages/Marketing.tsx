import { useState } from "react";
import { useFiltered } from "../api/hooks";
import type { KpiResponse } from "../api/types";
import { Card, PageHeader, Segmented } from "../components/Card";
import { ChartOrTable, HBar, TimeChart } from "../components/Charts";
import { DataTable } from "../components/DataTable";
import { KpiTile } from "../components/KpiTile";
import { Async } from "../components/States";
import { fmtDate, fmtInt, fmtMoney, fmtMonth, fmtNum, fmtPct } from "../lib/format";
import { colorFor } from "../lib/palette";

interface Marketing {
  period: { start: string; end: string };
  channels: { marketing_channel: string; channel_group: string; is_paid: boolean; spend: number; new_customers: number; clicks: number; impressions: number; cac: number | null; first_90d_revenue: number | null; first_90d_roas: number | null }[];
  monthly_trend: { month_start: string; marketing_channel: string; spend: number; new_customers: number; cac: number | null }[];
  campaigns: Record<string, unknown>[];
  attribution_note: string;
}

export default function Marketing() {
  const [trendMetric, setTrendMetric] = useState<"cac" | "spend" | "new_customers">("cac");
  const kpis = useFiltered<KpiResponse>("/kpis", { ids: ["marketing_spend", "new_customers", "customer_acquisition_cost", "marketing_efficiency_ratio"] });
  const mk = useFiltered<Marketing>("/analytics/marketing");
  return (
    <div className="space-y-4">
      <PageHeader title="Marketing" description="Spend, acquisition and acquisition cost by channel and campaign. Region filters apply to spend via campaign target region where supported." />
      <Async q={kpis} height={110}>
        {(d) => <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{d.kpis.map((k) => <KpiTile key={k.id} kpi={k} />)}</div>}
      </Async>
      <Async q={mk} empty={(d) => d.channels.length === 0}>
        {(d) => {
          const paid = [...new Set(d.monthly_trend.map((r) => r.marketing_channel))].sort();
          const byMonth = new Map<string, Record<string, unknown>>();
          d.monthly_trend.forEach((r) => {
            const row = byMonth.get(r.month_start) ?? { month: r.month_start };
            row[r.marketing_channel] = r[trendMetric];
            byMonth.set(r.month_start, row);
          });
          const trend = [...byMonth.values()];
          const fmt = trendMetric === "new_customers" ? fmtInt : (v: unknown) => fmtMoney(v, { compact: trendMetric === "spend" });
          return (
            <>
              <p className="text-xs text-ink-3">Channel figures for {fmtDate(d.period.start)} – {fmtDate(d.period.end)} (whole months). {d.attribution_note}</p>
              <div className="grid gap-4 xl:grid-cols-2">
                <Card title="New customers by acquisition channel">
                  <ChartOrTable rows={d.channels} filename="channels.csv"
                    columns={[{ key: "marketing_channel", label: "Channel" }, { key: "new_customers", label: "New customers", align: "right" }]}
                    chart={<HBar data={d.channels} label="marketing_channel" value="new_customers" fmt={fmtInt} />} />
                </Card>
                <Card title="Paid channel acquisition cost (CAC)" subtitle="Spend ÷ new customers acquired through the channel">
                  <ChartOrTable rows={d.channels.filter((c) => c.is_paid)} filename="cac.csv"
                    columns={[{ key: "marketing_channel", label: "Channel" }, { key: "cac", label: "CAC", align: "right", render: (r) => fmtMoney(r.cac) }]}
                    chart={<HBar data={d.channels.filter((c) => c.is_paid)} label="marketing_channel" value="cac" fmt={(v) => fmtMoney(v)} />} />
                </Card>
              </div>
              <Card title="Paid channel trend" actions={<Segmented label="Trend metric" value={trendMetric} onChange={setTrendMetric}
                options={[{ value: "cac", label: "CAC" }, { value: "spend", label: "Spend" }, { value: "new_customers", label: "New customers" }]} />}>
                <TimeChart data={trend} x="month" xFmt={fmtMonth} yFmt={fmt} height={300}
                  series={paid.map((c) => ({ key: c, label: c, color: colorFor(c, paid) }))} />
              </Card>
              <Card title="Channel scorecard">
                <DataTable rows={d.channels} filename="channel_scorecard.csv" columns={[
                  { key: "marketing_channel", label: "Channel" },
                  { key: "channel_group", label: "Group" },
                  { key: "spend", label: "Spend", align: "right", render: (r) => fmtMoney(r.spend) },
                  { key: "impressions", label: "Impressions", align: "right", render: (r) => fmtInt(r.impressions) },
                  { key: "clicks", label: "Clicks", align: "right", render: (r) => fmtInt(r.clicks) },
                  { key: "new_customers", label: "New customers", align: "right", render: (r) => fmtInt(r.new_customers) },
                  { key: "cac", label: "CAC", align: "right", render: (r) => fmtMoney(r.cac) },
                  { key: "first_90d_revenue", label: "First-90d revenue", align: "right", render: (r) => fmtMoney(r.first_90d_revenue) },
                  { key: "first_90d_roas", label: "90d ROAS", align: "right", render: (r) => (r.first_90d_roas === null ? "—" : `${fmtNum(r.first_90d_roas)}×`) },
                ]} />
              </Card>
              <Card title="Campaigns active in the period" subtitle="ROMI = first-90-day net revenue of acquired customers ÷ spend − 1">
                <DataTable rows={d.campaigns} filename="campaigns.csv" columns={[
                  { key: "campaign_name", label: "Campaign" },
                  { key: "marketing_channel", label: "Channel" },
                  { key: "target_region", label: "Region" },
                  { key: "start_date", label: "Start" },
                  { key: "end_date", label: "End" },
                  { key: "actual_spend", label: "Spend", align: "right", render: (r) => fmtMoney(r.actual_spend) },
                  { key: "customers_acquired", label: "Customers", align: "right", render: (r) => fmtInt(r.customers_acquired) },
                  { key: "cac", label: "CAC", align: "right", render: (r) => fmtMoney(r.cac) },
                  { key: "ctr", label: "CTR", align: "right", render: (r) => fmtPct(r.ctr, 2) },
                  { key: "first_90d_romi", label: "90d ROMI", align: "right", render: (r) => fmtPct(r.first_90d_romi, 0) },
                ]} />
              </Card>
            </>
          );
        }}
      </Async>
    </div>
  );
}
