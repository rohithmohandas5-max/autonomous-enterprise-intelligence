import { useState } from "react";
import { useApi } from "../api/hooks";
import { Card, LinkButton, PageHeader, Segmented } from "../components/Card";
import { HBar } from "../components/Charts";
import { DataTable } from "../components/DataTable";
import { Badge, Tag } from "../components/Badge";
import { Async } from "../components/States";
import { downloadUrl } from "../api/client";
import { fmtDate, fmtInt, fmtMoney, fmtNum, fmtPct } from "../lib/format";

interface Churn {
  available: boolean; message?: string; model: string; trained_at: string; as_of: string; definition: string;
  test_metrics: Record<string, number | Record<string, number>>;
  feature_importance: { feature: string; importance: number; std?: number }[] | null;
  candidates: { model_name: string; is_selected: boolean; metrics: Record<string, number> }[];
  cutoffs: Record<string, string[]> | null;
  risk_tiers: { risk_tier: string; customers: number; avg_probability: number; revenue_365d: number }[];
  by_segment_region: Record<string, unknown>[];
  customers: Record<string, unknown>[];
  label: string;
}

export default function ChurnPage() {
  const [tier, setTier] = useState<"high" | "medium" | "low">("high");
  const ch = useApi<Churn>("/churn", { risk_tier: tier, limit: 300 });
  return (
    <div className="space-y-4">
      <PageHeader title="Churn risk" description="Probability that a recently active customer places no order in the next 90 days. Trained and evaluated out-of-time with point-in-time features (no leakage from the future)."
        actions={<LinkButton href={downloadUrl("/export/churn.csv")}>CSV</LinkButton>} />
      <Async q={ch}>
        {(d) => !d.available ? <Card><p className="text-sm text-ink-2">{d.message}</p></Card> : (
          <>
            <div className="rounded-lg border border-line bg-white p-3 text-xs text-ink-2">
              <Tag tone="prediction">Prediction</Tag> <span className="ml-1">{d.label}.</span> <b>Definition:</b> {d.definition} Scores as of {fmtDate(d.as_of)}.
            </div>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {d.risk_tiers.sort((a, b) => ["high", "medium", "low"].indexOf(a.risk_tier) - ["high", "medium", "low"].indexOf(b.risk_tier)).map((t) => (
                <div key={t.risk_tier} className="card p-3">
                  <p className="flex items-center gap-2 text-xs font-medium text-ink-2"><Badge value={t.risk_tier} tone={t.risk_tier === "high" ? "critical" : t.risk_tier === "medium" ? "medium" : "low"} /> risk</p>
                  <p className="tabular mt-1 text-xl font-semibold">{fmtInt(t.customers)} customers</p>
                  <p className="tabular text-[11px] text-ink-3">avg probability {fmtPct(t.avg_probability, 0)} · 12m revenue {fmtMoney(t.revenue_365d, { compact: true })}</p>
                </div>
              ))}
              <div className="card p-3">
                <p className="text-xs font-medium text-ink-2">Model ({d.model.replace(/_/g, " ")})</p>
                <p className="tabular mt-1 text-xl font-semibold">ROC-AUC {fmtNum(d.test_metrics.roc_auc)}</p>
                <p className="tabular text-[11px] text-ink-3">test precision {fmtPct(d.test_metrics.precision, 0)} · recall {fmtPct(d.test_metrics.recall, 0)} · threshold {fmtNum(d.test_metrics.threshold)}</p>
              </div>
            </div>
            <div className="grid gap-4 xl:grid-cols-2">
              <Card title="Model comparison (held-out test cutoff)" subtitle="Includes a simple recency rule as a baseline">
                <DataTable rows={d.candidates.map((c) => ({ ...c.metrics, model_name: c.model_name, is_selected: c.is_selected }) as Record<string, unknown>)} columns={[
                  { key: "model_name", label: "Model", render: (r) => <span className={r.is_selected ? "font-semibold" : ""}>{String(r.model_name).replace(/_/g, " ")}{r.is_selected ? " ✓" : ""}</span> },
                  { key: "roc_auc", label: "ROC-AUC", align: "right", render: (r) => fmtNum(r.roc_auc) },
                  { key: "pr_auc", label: "PR-AUC", align: "right", render: (r) => fmtNum(r.pr_auc) },
                  { key: "precision", label: "Precision", align: "right", render: (r) => fmtPct(r.precision, 0) },
                  { key: "recall", label: "Recall", align: "right", render: (r) => fmtPct(r.recall, 0) },
                  { key: "f1", label: "F1", align: "right", render: (r) => fmtNum(r.f1) },
                  { key: "brier", label: "Brier", align: "right", render: (r) => fmtNum(r.brier) },
                ]} />
                {d.cutoffs && <p className="mt-2 text-[11px] text-ink-3">Train cutoffs {d.cutoffs.train?.[0]} … {d.cutoffs.train?.[d.cutoffs.train.length - 1]}; validation {d.cutoffs.validation?.join(", ")}; test {d.cutoffs.test?.join(", ")}.</p>}
              </Card>
              <Card title="What drives the model" subtitle="Permutation importance on the test set (drop in ROC-AUC when a feature is shuffled); association, not causation">
                {d.feature_importance?.length ? <HBar data={d.feature_importance.slice(0, 12)} label="feature" value="importance" fmt={(v) => fmtNum(v)} /> : <p className="text-sm text-ink-3">Not available.</p>}
              </Card>
            </div>
            <Card title="Customers to prioritise" subtitle="Sorted by expected revenue at risk (probability × trailing 12-month revenue)"
              actions={<Segmented label="Risk tier" value={tier} onChange={setTier} options={[{ value: "high", label: "High" }, { value: "medium", label: "Medium" }, { value: "low", label: "Low" }]} />}>
              <DataTable rows={d.customers} filename={`churn_${tier}.csv`} columns={[
                { key: "customer_id", label: "Customer" },
                { key: "segment", label: "Segment" },
                { key: "region", label: "Region" },
                { key: "churn_probability", label: "Probability", align: "right", render: (r) => fmtPct(r.churn_probability, 0) },
                { key: "recency_days", label: "Days since order", align: "right" },
                { key: "orders_365d", label: "Orders 12m", align: "right" },
                { key: "revenue_365d", label: "Revenue 12m", align: "right", render: (r) => fmtMoney(r.revenue_365d) },
                { key: "top_drivers", label: "Signals", sortable: false, render: (r) => <span className="text-[11px] text-ink-2">{((r.top_drivers as string[]) ?? []).join("; ")}</span> },
              ]} />
            </Card>
          </>
        )}
      </Async>
    </div>
  );
}
