import { useMemo, useState } from "react";
import { fmtMoney, fmtMonth, fmtPct } from "../lib/format";
import { seqColor } from "../lib/palette";

interface Cell { cohort_month: string; months_since_first_order: number; cohort_size: number; retention_rate: number; cumulative_revenue_per_customer: number }

/** Sequential single-hue heatmap; month 0 (always 100%) is omitted so the scale shows real variation. */
export function CohortHeatmap({ cells, metric }: { cells: Cell[]; metric: "retention" | "value" }) {
  const [hover, setHover] = useState<Cell | null>(null);
  const { cohorts, months, lookup, max } = useMemo(() => {
    const cohorts = [...new Set(cells.map((c) => String(c.cohort_month).slice(0, 10)))].sort().slice(-24);
    const months = [...new Set(cells.map((c) => c.months_since_first_order))].filter((m) => metric === "value" || m > 0).sort((a, b) => a - b);
    const lookup = new Map(cells.map((c) => [`${String(c.cohort_month).slice(0, 10)}|${c.months_since_first_order}`, c]));
    const vals = cells.filter((c) => metric === "value" || c.months_since_first_order > 0)
      .map((c) => Number(metric === "retention" ? c.retention_rate : c.cumulative_revenue_per_customer));
    return { cohorts, months, lookup, max: Math.max(...vals, 0.0001) };
  }, [cells, metric]);
  const val = (c: Cell) => Number(metric === "retention" ? c.retention_rate : c.cumulative_revenue_per_customer);
  const fmt = (c: Cell) => (metric === "retention" ? fmtPct(c.retention_rate, 0) : fmtMoney(c.cumulative_revenue_per_customer));
  return (
    <div>
      <div className="overflow-auto">
        <table className="border-separate text-[10px]" style={{ borderSpacing: 2 }} aria-label="Cohort table">
          <thead>
            <tr>
              <th className="px-1 text-left font-medium text-ink-3">Cohort</th>
              <th className="px-1 text-right font-medium text-ink-3">Size</th>
              {months.map((m) => <th key={m} className="w-10 text-center font-medium text-ink-3">M{m}</th>)}
            </tr>
          </thead>
          <tbody>
            {cohorts.map((co) => (
              <tr key={co}>
                <td className="whitespace-nowrap px-1 text-ink-2">{fmtMonth(co)}</td>
                <td className="tabular px-1 text-right text-ink-3">{lookup.get(`${co}|0`)?.cohort_size ?? lookup.get(`${co}|1`)?.cohort_size ?? ""}</td>
                {months.map((m) => {
                  const c = lookup.get(`${co}|${m}`);
                  if (!c) return <td key={m} className="h-6 w-10 rounded bg-[#f6f7f9]" />;
                  const t = val(c) / max;
                  return (
                    <td key={m} onMouseEnter={() => setHover(c)} onMouseLeave={() => setHover(null)}
                      className="tabular h-6 w-10 cursor-default rounded text-center"
                      style={{ background: seqColor(t), color: t > 0.55 ? "#fff" : "#191919" }}
                      title={`${fmtMonth(co)} cohort, month ${m}: ${fmt(c)}`}>
                      {fmt(c)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 h-4 text-[11px] text-ink-3">
        {hover ? `${fmtMonth(hover.cohort_month)} cohort (${hover.cohort_size} customers), month ${hover.months_since_first_order}: ${fmt(hover)}` :
          metric === "retention" ? "Share of the cohort placing a revenue order N months after their first-purchase month. Blank cells have not elapsed yet." :
            "Cumulative net revenue per cohort customer N months after first purchase."}
      </p>
    </div>
  );
}
