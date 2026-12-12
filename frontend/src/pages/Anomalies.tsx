import { useState } from "react";
import { useApi } from "../api/hooks";
import type { Anomaly, AnomalyResponse } from "../api/types";
import { Card, LinkButton, PageHeader, Segmented, Select } from "../components/Card";
import { DataTable } from "../components/DataTable";
import { Badge } from "../components/Badge";
import { Async, EmptyState } from "../components/States";
import { downloadUrl } from "../api/client";
import { fmtDate, fmtNum, fmtPct, fmtSignedPct, titleCase } from "../lib/format";

const METRICS = ["", "net_sales", "orders", "new_customers", "avg_days_to_deliver", "return_rate"];

export default function Anomalies() {
  const [sev, setSev] = useState<"low" | "medium" | "high" | "critical">("medium");
  const [metric, setMetric] = useState("");
  const [sel, setSel] = useState<Anomaly | null>(null);
  const q = useApi<AnomalyResponse>("/anomalies", { min_severity: sev, metric: metric || undefined, limit: 500 });
  return (
    <div className="space-y-4">
      <PageHeader title="Anomalies" description="Deviations from expected values after modelling weekday, annual seasonality, holidays and Black Friday. Company series are scored daily, regional and category series weekly, product return rates monthly with a binomial test."
        actions={<>
          <Segmented label="Minimum severity" value={sev} onChange={setSev} options={(["low", "medium", "high", "critical"] as const).map((s) => ({ value: s, label: titleCase(s) }))} />
          <Select label="Metric" value={metric} onChange={setMetric} options={METRICS.map((m) => ({ value: m, label: m ? titleCase(m) : "All metrics" }))} />
          <LinkButton href={downloadUrl("/export/anomalies.csv")}>CSV</LinkButton>
        </>} />
      <Async q={q}>
        {(d) => !d.available ? <Card><p className="text-sm text-ink-2">{d.message}</p></Card> : (
          <div className="grid gap-4 xl:grid-cols-5">
            <Card className="xl:col-span-3" title={`${d.anomalies!.length} anomalies`} subtitle={`Counts by severity: ${d.counts!.map((c) => `${c.severity} ${c.n}`).join(" · ")}`}>
              <DataTable rows={d.anomalies!} rowKey={(r) => r.anomaly_id} selectedKey={sel?.anomaly_id ?? null} onRowClick={setSel} maxHeight={620} columns={[
                { key: "severity", label: "Severity", render: (r) => <Badge value={r.severity} />, value: (r) => ["low", "medium", "high", "critical"].indexOf(r.severity) },
                { key: "metric", label: "Metric", render: (r) => titleCase(r.metric) },
                { key: "dimension_value", label: "Where", render: (r) => (r.dimension === "overall" ? "Company" : r.dimension_value) },
                { key: "period_start", label: "Period", render: (r) => `${fmtDate(r.period_start)}${r.period_end !== r.period_start ? ` → ${fmtDate(r.period_end)}` : ""}` },
                { key: "direction", label: "Direction", render: (r) => (r.direction === "spike" ? "▲ spike" : "▼ drop") },
                { key: "score", label: "Score", align: "right", render: (r) => fmtNum(r.score) },
              ]} />
            </Card>
            <Card className="xl:col-span-2" title="Details">
              {!sel ? <EmptyState title="Select an anomaly">Click a row to see the evidence and possible explanations.</EmptyState> : <Detail a={sel} />}
            </Card>
          </div>
        )}
      </Async>
      {q.data?.note && <p className="text-xs text-ink-3">{q.data.note}</p>}
    </div>
  );
}

function Detail({ a }: { a: Anomaly }) {
  const pct = a.metric === "return_rate";
  const f = (v: unknown) => (pct ? fmtPct(v, 2) : fmtNum(v));
  const ev = a.evidence ?? {};
  const contributors = (ev.contributors as { dimension: string; value: string; observed: number; expected: number }[] | null) ?? [];
  return (
    <div className="space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-2"><Badge value={a.severity} /><span className="font-medium">{titleCase(a.metric)}</span><span className="text-ink-2">{a.dimension === "overall" ? "company-wide" : `${a.dimension}: ${a.dimension_value}`}</span></div>
      <p className="text-xs text-ink-3">{fmtDate(a.period_start)} → {fmtDate(a.period_end)} · {a.grain} grain</p>
      <dl className="tabular grid grid-cols-2 gap-2 rounded-md bg-canvas p-3 text-xs">
        <dt className="text-ink-3">Observed</dt><dd className="text-right font-semibold">{f(a.observed)}</dd>
        <dt className="text-ink-3">Expected</dt><dd className="text-right">{f(a.expected)}</dd>
        {a.lower_bound !== null && <><dt className="text-ink-3">Expected range</dt><dd className="text-right">{f(a.lower_bound)} – {f(a.upper_bound)}</dd></>}
        <dt className="text-ink-3">Deviation</dt><dd className="text-right">{a.expected ? fmtSignedPct(a.observed / a.expected - 1) : "—"}</dd>
        <dt className="text-ink-3">Score</dt><dd className="text-right">{fmtNum(a.score)}</dd>
      </dl>
      <div>
        <p className="text-xs font-semibold text-ink-2">Possible explanations <span className="font-normal text-ink-3">(hypotheses, not confirmed causes)</span></p>
        <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-ink-2">
          {a.possible_explanations.length ? a.possible_explanations.map((e, i) => <li key={i}>{e}</li>) : <li>No supporting signal found.</li>}
        </ul>
      </div>
      {contributors.length > 0 && (
        <div>
          <p className="text-xs font-semibold text-ink-2">Breakdown in the same window</p>
          <ul className="tabular mt-1 space-y-0.5 text-xs text-ink-2">
            {contributors.slice(0, 6).map((c, i) => <li key={i} className="flex justify-between gap-2"><span>{c.value}</span><span>{fmtNum(c.observed)} vs {fmtNum(c.expected)} expected</span></li>)}
          </ul>
        </div>
      )}
      <details className="text-xs text-ink-3"><summary className="cursor-pointer">Method & raw evidence</summary><p className="mt-1">{a.method}</p><pre className="mt-1 max-h-48 overflow-auto rounded bg-canvas p-2 text-[10px]">{JSON.stringify(ev, null, 2)}</pre></details>
    </div>
  );
}
