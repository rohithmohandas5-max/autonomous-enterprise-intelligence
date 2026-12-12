import { useState } from "react";
import { useFiltered } from "../api/hooks";
import type { KpiResponse } from "../api/types";
import { Card, PageHeader, Segmented } from "../components/Card";
import { ChartOrTable, HBar, TimeChart } from "../components/Charts";
import { DataTable } from "../components/DataTable";
import { KpiTile } from "../components/KpiTile";
import { Badge } from "../components/Badge";
import { Async } from "../components/States";
import { fmtInt, fmtMoney, fmtMonth, fmtNum, fmtPct } from "../lib/format";
import { colorFor } from "../lib/palette";

interface Ops {
  fulfilment_by_region_month: { month_start: string; region: string; on_time_delivery_rate: number; avg_days_to_deliver: number; orders: number }[];
  inventory: Record<string, unknown>[];
  stock_status: { stock_status: string; products: number; value: number }[];
  stockout_trend: { month: string; category: string; stockout_rate: number }[];
  suppliers: Record<string, unknown>[];
}

const STATUS_TONE: Record<string, string> = { "Out of stock": "critical", "Below reorder point (on order)": "medium", Healthy: "pass" };

export default function Operations() {
  const [fm, setFm] = useState<"on_time_delivery_rate" | "avg_days_to_deliver">("on_time_delivery_rate");
  const kpis = useFiltered<KpiResponse>("/kpis", { ids: ["orders", "units_sold", "cancellation_rate", "on_time_delivery_rate", "avg_days_to_deliver", "stockout_rate", "inventory_turnover"] });
  const ops = useFiltered<Ops>("/analytics/operations");
  return (
    <div className="space-y-4">
      <PageHeader title="Operations & inventory" description="Fulfilment speed and reliability, stock position, stock-outs and supplier performance." />
      <Async q={kpis} height={110}>
        {(d) => <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">{d.kpis.map((k) => <KpiTile key={k.id} kpi={k} />)}</div>}
      </Async>
      <Async q={ops}>
        {(d) => {
          const regions = [...new Set(d.fulfilment_by_region_month.map((r) => r.region))].sort();
          const fRows = pivot(d.fulfilment_by_region_month, "month_start", "region", fm).slice(-24);
          const cats = [...new Set(d.stockout_trend.map((r) => r.category))].sort();
          const sRows = pivot(d.stockout_trend, "month", "category", "stockout_rate").slice(-24);
          return (
            <>
              <div className="grid gap-4 xl:grid-cols-2">
                <Card title="Fulfilment by region" subtitle="Monthly, last 24 months (recent orders still in transit are excluded)"
                  actions={<Segmented label="Fulfilment metric" value={fm} onChange={setFm} options={[{ value: "on_time_delivery_rate", label: "On-time %" }, { value: "avg_days_to_deliver", label: "Days to deliver" }]} />}>
                  <TimeChart data={fRows} x="month" xFmt={fmtMonth} yFmt={fm === "on_time_delivery_rate" ? (v) => fmtPct(v, 0) : fmtNum}
                    series={regions.map((r) => ({ key: r, label: r, color: colorFor(r, regions) }))} />
                </Card>
                <Card title="Stock-out rate by category" subtitle="Share of product-weeks with zero closing stock">
                  <TimeChart data={sRows} x="month" xFmt={fmtMonth} yFmt={(v) => fmtPct(v, 0)}
                    series={cats.map((c) => ({ key: c, label: c, color: colorFor(c, cats) }))} />
                </Card>
              </div>
              <div className="grid gap-4 xl:grid-cols-3">
                <Card title="Stock status (latest week)">
                  <ChartOrTable rows={d.stock_status} filename="stock_status.csv"
                    columns={[{ key: "stock_status", label: "Status" }, { key: "products", label: "Products", align: "right" }, { key: "value", label: "Value", align: "right", render: (r) => fmtMoney(r.value) }]}
                    chart={<HBar data={d.stock_status} label="stock_status" value="products" fmt={fmtInt} />} />
                </Card>
                <Card className="xl:col-span-2" title="Suppliers">
                  <DataTable rows={d.suppliers} filename="suppliers.csv" maxHeight={300} columns={[
                    { key: "supplier_name", label: "Supplier" },
                    { key: "supplier_country_code", label: "Country" },
                    { key: "products", label: "Products", align: "right" },
                    { key: "standard_lead_time_days", label: "Lead time (d)", align: "right" },
                    { key: "stockout_rate_52w", label: "Stock-out rate 52w", align: "right", render: (r) => fmtPct(r.stockout_rate_52w) },
                  ]} />
                </Card>
              </div>
              <Card title="Inventory position" subtitle="Lowest cover first; weeks of cover = on-hand ÷ average weekly demand (last 8 weeks)">
                <DataTable rows={d.inventory} filename="inventory.csv" columns={[
                  { key: "product_name", label: "Product" },
                  { key: "category", label: "Category" },
                  { key: "supplier_name", label: "Supplier" },
                  { key: "stock_status", label: "Status", render: (r) => <Badge value={String(r.stock_status)} tone={STATUS_TONE[String(r.stock_status)]} /> },
                  { key: "on_hand_units", label: "On hand", align: "right", render: (r) => fmtInt(r.on_hand_units) },
                  { key: "units_on_order", label: "On order", align: "right", render: (r) => fmtInt(r.units_on_order) },
                  { key: "avg_weekly_demand_8w", label: "Weekly demand", align: "right", render: (r) => fmtNum(r.avg_weekly_demand_8w) },
                  { key: "weeks_of_cover", label: "Weeks cover", align: "right", render: (r) => fmtNum(r.weeks_of_cover) },
                  { key: "stockout_weeks_52w", label: "Stock-out wks 52w", align: "right" },
                  { key: "on_hand_value", label: "Value", align: "right", render: (r) => fmtMoney(r.on_hand_value) },
                ]} />
              </Card>
            </>
          );
        }}
      </Async>
    </div>
  );
}

function pivot<T extends Record<string, unknown>>(rows: T[], x: keyof T, series: keyof T, value: keyof T): Record<string, unknown>[] {
  const m = new Map<string, Record<string, unknown>>();
  rows.forEach((r) => {
    const k = String(r[x]);
    const row = m.get(k) ?? { month: k };
    row[String(r[series])] = r[value];
    m.set(k, row);
  });
  return [...m.values()].sort((a, b) => String(a.month).localeCompare(String(b.month)));
}
