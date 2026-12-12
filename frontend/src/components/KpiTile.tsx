import clsx from "clsx";
import { fmtPts, fmtSignedPct, fmtUnit, num } from "../lib/format";

export interface Kpi {
  id: string;
  name: string;
  domain: string;
  unit: string;
  value: number | null;
  previous_value: number | null;
  change: number | null;
  year_ago_value: number | null;
  higher_is_better: boolean | null;
  note: string | null;
  definition: { formula: string; meaning: string; limitations: string };
}

export function KpiTile({ kpi }: { kpi: Kpi }) {
  const change = num(kpi.change);
  const good = change === null || kpi.higher_is_better === null ? null : (change > 0) === kpi.higher_is_better;
  const yoy = num(kpi.value) !== null && num(kpi.year_ago_value) ? (kpi.value as number) / (kpi.year_ago_value as number) - 1 : null;
  return (
    <div className="card flex flex-col gap-1 p-3" title={`${kpi.definition.meaning}\nFormula: ${kpi.definition.formula}`}>
      <p className="text-xs font-medium text-ink-2">{kpi.name}</p>
      <p className="tabular text-2xl font-semibold tracking-tight">{fmtUnit(kpi.value, kpi.unit, true)}</p>
      {kpi.note ? (
        <p className="text-[11px] text-ink-3">{kpi.note}</p>
      ) : (
        <div className="flex flex-wrap items-center gap-x-2 text-[11px] text-ink-3">
          {change !== null && (
            <span className={clsx("tabular font-semibold", good === null ? "text-ink-2" : good ? "text-good-text" : "text-critical")}>
              {change > 0 ? "▲" : change < 0 ? "▼" : "■"} {kpi.unit === "percent" ? fmtPts(change) : fmtSignedPct(change)}
            </span>
          )}
          <span>vs previous period</span>
          {yoy !== null && kpi.unit !== "percent" && <span className="tabular">· YoY {fmtSignedPct(yoy)}</span>}
        </div>
      )}
    </div>
  );
}
