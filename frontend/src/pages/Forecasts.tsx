import { useState } from "react";
import { useApi, useFilterOptions } from "../api/hooks";
import type { ForecastResponse } from "../api/types";
import { Card, LinkButton, PageHeader, Select } from "../components/Card";
import { BandChart, ChartOrTable } from "../components/Charts";
import { DataTable } from "../components/DataTable";
import { Tag } from "../components/Badge";
import { Async } from "../components/States";
import { downloadUrl } from "../api/client";
import { fmtDate, fmtMoney, fmtPct } from "../lib/format";

export default function Forecasts() {
  const [region, setRegion] = useState("");
  const [view, setView] = useState<"forecast" | "backtest">("forecast");
  const opts = useFilterOptions();
  const fc = useApi<ForecastResponse>("/forecasts", { region: region || undefined });
  return (
    <div className="space-y-4">
      <PageHeader title="Forecasts" description="Daily net sales forecasts, 90 days ahead. Candidate models are compared on rolling-origin backtests (time-ordered, no random splits) against seasonal-naive baselines."
        actions={<>
          <Select label="Series" value={region} onChange={setRegion} options={[{ value: "", label: "Company total" }, ...(opts.data?.regions ?? []).map((r) => ({ value: r, label: r }))]} />
          <Select label="View" value={view} onChange={(v) => setView(v as "forecast" | "backtest")} options={[{ value: "forecast", label: "Forecast" }, { value: "backtest", label: "Backtest" }]} />
          <LinkButton href={downloadUrl("/export/forecast.csv")}>CSV</LinkButton>
        </>} />
      <Async q={fc}>
        {(d) => !d.available ? (
          <Card><p className="text-sm text-ink-2">{d.message}</p></Card>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Selected model" value={d.model!.replace(/_/g, " ")} />
              <Stat label="Backtest MAPE" value={fmtPct(d.metrics?.mean_mape)} />
              <Stat label="80% interval coverage (backtest)" value={fmtPct(d.metrics?.coverage_80, 0)} />
              <Stat label="Predicted next 90 days" value={fmtMoney(d.forecast!.reduce((a, p) => a + p.predicted, 0), { compact: true })} tag />
            </div>
            <Card title={<span className="flex items-center gap-2">{view === "forecast" ? "Last 365 days and 90-day forecast" : "Backtest: predictions vs actuals on held-out windows"} <Tag tone="prediction">Prediction</Tag></span>}
              subtitle={d.notes ?? undefined}>
              {view === "forecast" ? (() => {
                const rows = [
                  ...d.history!.map((h) => ({ date: h.date, actual: h.actual, predicted: null, lower_80: null, upper_80: null })),
                  ...d.forecast!.map((p) => ({ date: p.forecast_date, actual: null, predicted: p.predicted, lower_80: p.lower_80, upper_80: p.upper_80 })),
                ];
                return <ChartOrTable rows={d.forecast!} filename="forecast.csv"
                  columns={[{ key: "forecast_date", label: "Date" }, { key: "predicted", label: "Predicted", align: "right", render: (r) => fmtMoney(r.predicted) },
                    { key: "lower_80", label: "80% low", align: "right", render: (r) => fmtMoney(r.lower_80) }, { key: "upper_80", label: "80% high", align: "right", render: (r) => fmtMoney(r.upper_80) },
                    { key: "lower_95", label: "95% low", align: "right", render: (r) => fmtMoney(r.lower_95) }, { key: "upper_95", label: "95% high", align: "right", render: (r) => fmtMoney(r.upper_95) }]}
                  chart={<BandChart data={rows} x="date" actualKey="actual" predKey="predicted" lowKey="lower_80" highKey="upper_80" xFmt={fmtDate} height={340} />} />;
              })() : (
                <BandChart data={d.backtest!.map((p) => ({ ...p, date: p.forecast_date }))} x="date" actualKey="actual" predKey="predicted" lowKey="lower_80" highKey="upper_80" xFmt={fmtDate} height={340} predLabel="Backtest prediction" />
              )}
            </Card>
            <div className="grid gap-4 xl:grid-cols-2">
              <Card title="Model comparison" subtitle="Mean across 3 rolling-origin folds of 90 days; lowest MAPE is selected">
                <DataTable rows={d.candidates!.map((c) => ({ ...c.metrics, model_name: c.model_name, is_selected: c.is_selected }) as Record<string, unknown>)} columns={[
                  { key: "model_name", label: "Model", render: (r) => <span className={r.is_selected ? "font-semibold" : ""}>{String(r.model_name).replace(/_/g, " ")}{r.is_selected ? " ✓" : ""}{r.is_baseline ? " (baseline)" : ""}</span> },
                  { key: "mean_mape", label: "MAPE", align: "right", render: (r) => fmtPct(r.mean_mape) },
                  { key: "mean_mae", label: "MAE", align: "right", render: (r) => fmtMoney(r.mean_mae) },
                  { key: "mean_rmse", label: "RMSE", align: "right", render: (r) => fmtMoney(r.mean_rmse) },
                  { key: "mean_abs_total_error_pct", label: "Total error", align: "right", render: (r) => fmtPct(r.mean_abs_total_error_pct) },
                  { key: "coverage_80", label: "80% cover", align: "right", render: (r) => fmtPct(r.coverage_80, 0) },
                ]} />
              </Card>
              <Card title="Forecast by month">
                <DataTable rows={d.forecast_monthly!} columns={[
                  { key: "month", label: "Month" },
                  { key: "predicted", label: "Predicted net sales", align: "right", render: (r) => fmtMoney(r.predicted) },
                  { key: "days", label: "Days", align: "right" },
                ]} />
                <p className="mt-2 text-[11px] text-ink-3">{d.label}. Trained {fmtDate(d.trained_at)} on data to {fmtDate(d.data_cutoff)}.</p>
              </Card>
            </div>
          </>
        )}
      </Async>
    </div>
  );
}

function Stat({ label, value, tag }: { label: string; value: string; tag?: boolean }) {
  return (
    <div className="card p-3">
      <p className="flex items-center gap-1.5 text-xs font-medium text-ink-2">{label}{tag && <Tag tone="prediction">Prediction</Tag>}</p>
      <p className="tabular mt-1 text-xl font-semibold capitalize">{value}</p>
    </div>
  );
}
