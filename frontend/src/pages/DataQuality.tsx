import { useAuth } from "../lib/auth";
import { useState } from "react";
import { useApi } from "../api/hooks";
import { Card, LinkButton, PageHeader } from "../components/Card";
import { TimeChart } from "../components/Charts";
import { DataTable } from "../components/DataTable";
import { Badge } from "../components/Badge";
import { Async, EmptyState } from "../components/States";
import { downloadUrl } from "../api/client";
import { fmtDate, fmtInt, fmtPct, titleCase } from "../lib/format";
import { STATUS } from "../lib/palette";

interface Dq {
  latest_run: { run_id: string; status: string; started_at: string; finished_at: string; trigger: string } | null;
  results: Record<string, unknown>[];
  by_dimension: { dimension: string; pass: number; warn: number; fail: number }[];
  history: { run_id: string; started_at: string; status: string; pass: number; warn: number; fail: number; pass_rate: number }[];
  datasets: Record<string, unknown>[];
  quarantine: { dataset: string; rule: string; reason: string; sampled_rows: number }[];
}

export default function DataQuality() {
  const { can } = useAuth();
  const inspect = can("admin");
  const q = useApi<Dq>("/data-quality");
  const [ds, setDs] = useState<string | null>(null);
  const samples = useApi<Record<string, unknown>[]>(`/data-quality/quarantine/${ds}`, { limit: 50 }, inspect && !!ds);
  return (
    <div className="space-y-4">
      <PageHeader title="Data quality" description="Every pipeline run validates completeness, validity, uniqueness, consistency, referential integrity, freshness, volume and schema drift. Rows that fail are quarantined, not loaded. dbt tests are included."
        actions={<LinkButton href={downloadUrl("/export/data-quality.csv")}>CSV</LinkButton>} />
      <Async q={q}>
        {(d) => !d.latest_run ? <EmptyState title="No data quality results yet">Run the pipeline to populate checks.</EmptyState> : (() => {
          const total = d.results.length;
          const pass = d.results.filter((r) => r.status === "pass").length;
          const warn = d.results.filter((r) => r.status === "warn").length;
          const fail = d.results.filter((r) => r.status === "fail").length;
          const loaded = d.datasets.reduce((a, x) => a + Number(x.rows_loaded ?? 0), 0);
          const quarantined = d.datasets.reduce((a, x) => a + Number(x.rows_quarantined ?? 0), 0);
          return (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
                <Tile label="Checks passed" value={`${pass} / ${total}`} sub={fmtPct(pass / total)} />
                <Tile label="Warnings" value={fmtInt(warn)} badge={<Badge value="warn" />} />
                <Tile label="Failures" value={fmtInt(fail)} badge={<Badge value={fail ? "fail" : "pass"} />} />
                <Tile label="Rows loaded" value={fmtInt(loaded)} sub={`${fmtInt(quarantined)} quarantined (${fmtPct(quarantined / Math.max(loaded + quarantined, 1), 2)})`} />
                <Tile label="Latest run" value={titleCase(d.latest_run.status)} sub={`${fmtDate(d.latest_run.started_at)} · ${d.latest_run.trigger}`} />
              </div>
              <div className="grid gap-4 xl:grid-cols-2">
                <Card title="Checks by dimension">
                  <DataTable rows={d.by_dimension} columns={[
                    { key: "dimension", label: "Dimension", render: (r) => titleCase(String(r.dimension)) },
                    { key: "pass", label: "Pass", align: "right" }, { key: "warn", label: "Warn", align: "right" }, { key: "fail", label: "Fail", align: "right" },
                  ]} />
                </Card>
                <Card title="Pass rate over pipeline runs">
                  {d.history.length > 1 ? (
                    <TimeChart data={d.history} x="started_at" xFmt={fmtDate} yFmt={(v) => fmtPct(v, 0)} series={[{ key: "pass_rate", label: "Pass rate", color: STATUS.good }]} height={220} />
                  ) : <p className="text-sm text-ink-3">Only one run so far — history appears after further runs.</p>}
                </Card>
              </div>
              <Card title="Check results" subtitle="Warnings and failures first">
                <DataTable rows={d.results} filename="data_quality_checks.csv" columns={[
                  { key: "status", label: "Status", render: (r) => <Badge value={String(r.status)} /> },
                  { key: "check_name", label: "Check" },
                  { key: "dimension", label: "Dimension" },
                  { key: "dataset", label: "Dataset" },
                  { key: "observed_value", label: "Observed", align: "right", render: (r) => fmtPrecise(r.observed_value) },
                  { key: "threshold", label: "Threshold", render: (r) => <span className="whitespace-nowrap text-ink-2">{r.threshold == null || r.threshold === "" ? "—" : String(r.threshold)}</span> },
                  { key: "failing_rows", label: "Failing rows", align: "right", render: (r) => fmtInt(r.failing_rows) },
                  { key: "source", label: "Source" },
                ]} />
              </Card>
              <div className="grid gap-4 xl:grid-cols-2">
                <Card title="Dataset loads (latest ingestion)">
                  <DataTable rows={d.datasets} filename="dataset_loads.csv" columns={[
                    { key: "dataset", label: "Dataset" },
                    { key: "rows_read", label: "Read", align: "right", render: (r) => fmtInt(r.rows_read) },
                    { key: "duplicates_removed", label: "Duplicates", align: "right", render: (r) => fmtInt(r.duplicates_removed) },
                    { key: "rows_quarantined", label: "Quarantined", align: "right", render: (r) => fmtInt(r.rows_quarantined) },
                    { key: "rows_loaded", label: "Loaded", align: "right", render: (r) => fmtInt(r.rows_loaded) },
                    { key: "values_standardised", label: "Standardised", align: "right", render: (r) => fmtInt(r.values_standardised) },
                    { key: "schema_changed", label: "Schema change", render: (r) => (r.schema_changed ? <Badge value="changed" tone="warn" /> : "no") },
                  ]} />
                </Card>
                <Card title="Quarantine" subtitle={inspect ? "Click a row to inspect sampled records" : "Record details require administrator access"}>
                  <DataTable rows={d.quarantine} onRowClick={inspect ? (r) => setDs(String(r.dataset)) : undefined} columns={[
                    { key: "dataset", label: "Dataset" }, { key: "rule", label: "Rule" }, { key: "reason", label: "Reason" },
                    { key: "sampled_rows", label: "Rows", align: "right" },
                  ]} />
                </Card>
              </div>
              {ds && (
                <Card title={`Quarantined records: ${ds}`} subtitle="Up to 50 sampled rows" actions={<button className="text-xs text-brand" onClick={() => setDs(null)}>Close</button>}>
                  <Async q={samples} empty={(x) => x.length === 0}>
                    {(x) => <DataTable rows={x} columns={[{ key: "rule", label: "Rule" }, { key: "reason", label: "Reason" },
                      { key: "record", label: "Record", sortable: false, render: (r) => <code className="text-[10px]">{JSON.stringify(r.record)}</code> }]} />}
                  </Async>
                </Card>
              )}
            </>
          );
        })()}
      </Async>
    </div>
  );
}

function fmtPrecise(v: unknown): string {
  const n = Number(v);
  if (v === null || v === undefined || !Number.isFinite(n)) return "—";
  return Math.abs(n) >= 100 || Number.isInteger(n) ? n.toLocaleString("en-US", { maximumFractionDigits: 1 }) : n.toPrecision(3);
}

function Tile({ label, value, sub, badge }: { label: string; value: string; sub?: string; badge?: React.ReactNode }) {
  return (
    <div className="card p-3">
      <p className="flex items-center gap-2 text-xs font-medium text-ink-2">{label}{badge}</p>
      <p className="tabular mt-1 text-xl font-semibold">{value}</p>
      {sub && <p className="text-[11px] text-ink-3">{sub}</p>}
    </div>
  );
}
