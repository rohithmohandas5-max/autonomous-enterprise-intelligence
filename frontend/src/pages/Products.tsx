import { useState } from "react";
import { useApi, useFilterOptions } from "../api/hooks";
import { Card, LinkButton, PageHeader, Select } from "../components/Card";
import { HBar } from "../components/Charts";
import { DataTable } from "../components/DataTable";
import { Async } from "../components/States";
import { downloadUrl } from "../api/client";
import { fmtInt, fmtMoney, fmtPct, fmtSignedPct } from "../lib/format";

interface Product extends Record<string, unknown> {
  product_id: string; product_name: string; category: string; brand: string; supplier_name: string;
  units_t12m: number; net_sales_t12m: number; gross_profit_t12m: number; gross_margin: number;
  return_rate: number; net_sales_yoy_growth: number | null; category_rank_t12m: number;
}

export default function Products() {
  const [category, setCategory] = useState("");
  const opts = useFilterOptions();
  const products = useApi<Product[]>("/analytics/products", { category: category || undefined, limit: 500 });
  return (
    <div className="space-y-4">
      <PageHeader title="Products" description="Trailing 12-month product performance (to the latest order date). Margins are after discounts and before returns; return rate is units returned / units sold."
        actions={<>
          <Select label="Category" value={category} onChange={setCategory} options={[{ value: "", label: "All categories" }, ...(opts.data?.categories ?? []).map((c) => ({ value: c, label: c }))]} />
          <LinkButton href={downloadUrl("/export/products.csv")}>CSV</LinkButton>
        </>} />
      <Async q={products} empty={(d) => d.length === 0}>
        {(d) => {
          const growth = d.filter((p) => p.net_sales_yoy_growth !== null && p.net_sales_t12m > 20000);
          const movers = [...growth].sort((a, b) => (b.net_sales_yoy_growth ?? 0) - (a.net_sales_yoy_growth ?? 0));
          const moversShown = [...movers.slice(0, 6), ...movers.slice(-6)].map((p) => ({ name: p.product_name, growth: p.net_sales_yoy_growth }));
          const returns = [...d].filter((p) => p.units_t12m >= 50).sort((a, b) => b.return_rate - a.return_rate).slice(0, 10);
          return (
            <>
              <div className="grid gap-4 xl:grid-cols-2">
                <Card title="Top products by net sales (12m)">
                  <HBar data={d.slice(0, 12)} label="product_name" value="net_sales_t12m" fmt={(v) => fmtMoney(v, { compact: true })} />
                </Card>
                <Card title="Biggest movers (YoY net sales growth)" subtitle="Products with > $20k trailing sales; top and bottom six">
                  {moversShown.length ? <HBar data={moversShown} label="name" value="growth" fmt={(v) => fmtSignedPct(v, 0)} diverging /> : <p className="text-sm text-ink-3">Not enough history.</p>}
                </Card>
              </div>
              <Card title="Highest return rates" subtitle="Products with at least 50 units sold in 12 months">
                <HBar data={returns} label="product_name" value="return_rate" fmt={(v) => fmtPct(v)} color="#ec4647" />
              </Card>
              <Card title={`All products (${d.length})`}>
                <DataTable rows={d} filename="products.csv" rowKey={(r) => r.product_id} columns={[
                  { key: "product_name", label: "Product" },
                  { key: "category", label: "Category" },
                  { key: "brand", label: "Brand" },
                  { key: "supplier_name", label: "Supplier" },
                  { key: "units_t12m", label: "Units", align: "right", render: (r) => fmtInt(r.units_t12m) },
                  { key: "net_sales_t12m", label: "Net sales", align: "right", render: (r) => fmtMoney(r.net_sales_t12m) },
                  { key: "gross_margin", label: "Margin", align: "right", render: (r) => fmtPct(r.gross_margin) },
                  { key: "return_rate", label: "Return rate", align: "right", render: (r) => fmtPct(r.return_rate) },
                  { key: "net_sales_yoy_growth", label: "YoY", align: "right", render: (r) => fmtSignedPct(r.net_sales_yoy_growth) },
                  { key: "category_rank_t12m", label: "Rank in category", align: "right" },
                ]} />
              </Card>
            </>
          );
        }}
      </Async>
    </div>
  );
}
