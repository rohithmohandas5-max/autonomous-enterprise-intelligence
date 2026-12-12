import { useState } from "react";
import { useApi, useFiltered } from "../api/hooks";
import type { KpiResponse } from "../api/types";
import { Card, PageHeader, Segmented } from "../components/Card";
import { ChartOrTable, HBar, TimeChart, VBar } from "../components/Charts";
import { CohortHeatmap } from "../components/CohortHeatmap";
import { DataTable } from "../components/DataTable";
import { KpiTile } from "../components/KpiTile";
import { Async } from "../components/States";
import { fmtInt, fmtMoney, fmtMonth, fmtNum } from "../lib/format";
import { useFilters } from "../lib/filters";

const IDS = ["active_customers", "new_customers", "first_time_buyers", "returning_customers", "repeat_purchase_rate",
  "customer_retention_rate", "customer_churn_rate", "revenue_per_customer", "clv_12m"];

interface CustomerOverview {
  lifecycle: { lifecycle_status: string; customers: number; lifetime_revenue: number }[];
  rfm_segments: { rfm_segment: string; customers: number; avg_recency_days: number; avg_frequency: number; revenue_12m: number }[];
  segments: { segment: string; customers: number; active: number; avg_lifetime_revenue: number; avg_lifetime_orders: number }[];
  acquisition_by_month: { month: string; acquisition_channel: string; new_customers: number }[];
}

export default function Customers() {
  const { filters } = useFilters();
  const [cohortMetric, setCohortMetric] = useState<"retention" | "value">("retention");
  const kpis = useFiltered<KpiResponse>("/kpis", { ids: IDS });
  const overview = useFiltered<CustomerOverview>("/analytics/customers");
  const cohorts = useApi<{ cells: never[] }>("/analytics/cohorts", { max_months: 12 });
  const flows = useApi<{ month: string; active: number; first_time: number; retained: number; reactivated: number }[]>("/analytics/customer-flows");
  const ignored = [filters.categories.length && "category", filters.channels.length && "channel"].filter(Boolean);

  return (
    <div className="space-y-4">
      <PageHeader title="Customers & retention" description="Acquisition, activity, retention cohorts and RFM segmentation. A customer is active in a period if they placed a non-cancelled order." />
      <Async q={kpis} height={110}>
        {(d) => <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">{d.kpis.map((k) => <KpiTile key={k.id} kpi={k} />)}</div>}
      </Async>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Monthly active customers by type" subtitle="First-time, retained from the previous month, or reactivated after a gap (all regions)">
          <Async q={flows} empty={(d) => d.length === 0}>
            {(d) => <ChartOrTable rows={d} filename="customer_flows.csv"
              columns={[{ key: "month", label: "Month" }, { key: "first_time", label: "First-time", align: "right" }, { key: "retained", label: "Retained", align: "right" }, { key: "reactivated", label: "Reactivated", align: "right" }]}
              chart={<VBar data={d.slice(-24)} x="month" xFmt={fmtMonth} stacked yFmt={fmtInt}
                series={[{ key: "first_time", label: "First-time" }, { key: "retained", label: "Retained" }, { key: "reactivated", label: "Reactivated" }]} />} />}
          </Async>
        </Card>
        <Card title="Customer lifecycle status" subtitle={`As of the latest order date · active ≤ 90 days since last order, lapsed ≤ 180, churned > 180${ignored.length ? ` · ${ignored.join(", ")} filter not applicable` : ""}`}>
          <Async q={overview} empty={(d) => d.lifecycle.length === 0}>
            {(d) => <ChartOrTable rows={d.lifecycle} filename="lifecycle.csv"
              columns={[{ key: "lifecycle_status", label: "Status" }, { key: "customers", label: "Customers", align: "right" }, { key: "lifetime_revenue", label: "Lifetime revenue", align: "right", render: (r) => fmtMoney(r.lifetime_revenue) }]}
              chart={<HBar data={d.lifecycle} label="lifecycle_status" value="customers" fmt={fmtInt} />} />}
          </Async>
        </Card>
      </div>
      <Card title="Cohort analysis" subtitle="Monthly first-purchase cohorts (last 24)"
        actions={<Segmented label="Cohort metric" value={cohortMetric} onChange={setCohortMetric} options={[{ value: "retention", label: "Retention" }, { value: "value", label: "Cumulative value" }]} />}>
        <Async q={cohorts} empty={(d) => d.cells.length === 0}>{(d) => <CohortHeatmap cells={d.cells} metric={cohortMetric} />}</Async>
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="RFM segments (trailing 12 months)" subtitle="Recency, frequency and monetary quintile scores">
          <Async q={overview} empty={(d) => d.rfm_segments.length === 0}>
            {(d) => <DataTable rows={d.rfm_segments} filename="rfm_segments.csv" columns={[
              { key: "rfm_segment", label: "Segment" },
              { key: "customers", label: "Customers", align: "right", render: (r) => fmtInt(r.customers) },
              { key: "avg_recency_days", label: "Avg recency (d)", align: "right", render: (r) => fmtNum(r.avg_recency_days) },
              { key: "avg_frequency", label: "Avg orders", align: "right", render: (r) => fmtNum(r.avg_frequency) },
              { key: "revenue_12m", label: "Revenue 12m", align: "right", render: (r) => fmtMoney(r.revenue_12m) },
            ]} />}
          </Async>
        </Card>
        <Card title="Customer segments" subtitle="Business segment profile (lifetime)">
          <Async q={overview} empty={(d) => d.segments.length === 0}>
            {(d) => <DataTable rows={d.segments} filename="segments.csv" columns={[
              { key: "segment", label: "Segment" },
              { key: "customers", label: "Customers", align: "right", render: (r) => fmtInt(r.customers) },
              { key: "active", label: "Active", align: "right", render: (r) => fmtInt(r.active) },
              { key: "avg_lifetime_revenue", label: "Avg lifetime revenue", align: "right", render: (r) => fmtMoney(r.avg_lifetime_revenue) },
              { key: "avg_lifetime_orders", label: "Avg orders", align: "right", render: (r) => fmtNum(r.avg_lifetime_orders) },
            ]} />}
          </Async>
        </Card>
      </div>
      <Card title="New customers by acquisition channel" subtitle="Monthly sign-ups (excludes customers acquired before the data history)">
        <Async q={overview} empty={(d) => d.acquisition_by_month.length === 0}>
          {(d) => {
            const channels = [...new Set(d.acquisition_by_month.map((r) => r.acquisition_channel))].sort();
            const byMonth = new Map<string, Record<string, unknown>>();
            d.acquisition_by_month.forEach((r) => {
              const row = byMonth.get(r.month) ?? { month: r.month };
              row[r.acquisition_channel] = r.new_customers;
              byMonth.set(r.month, row);
            });
            const rows = [...byMonth.values()];
            const top = channels.slice(0, 8);
            return <TimeChart data={rows} x="month" xFmt={fmtMonth} yFmt={fmtInt} height={300} series={top.map((c) => ({ key: c, label: c }))} />;
          }}
        </Async>
      </Card>
    </div>
  );
}
