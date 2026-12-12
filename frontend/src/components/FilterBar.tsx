import { useFilterOptions } from "../api/hooks";
import { activeFilterCount, useFilters } from "../lib/filters";
import { MultiSelect } from "./MultiSelect";

const PRESETS: { label: string; days: number | null }[] = [
  { label: "Last 30d", days: 30 },
  { label: "Last 90d", days: 90 },
  { label: "Last 365d", days: 365 },
];

function shift(iso: string, days: number): string {
  const d = new Date(iso + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}

export function FilterBar() {
  const { filters, update, reset } = useFilters();
  const opts = useFilterOptions();
  const max = opts.data?.date_range.max ? String(opts.data.date_range.max).slice(0, 10) : undefined;
  const min = opts.data?.date_range.min ? String(opts.data.date_range.min).slice(0, 10) : undefined;
  const n = activeFilterCount(filters);
  return (
    <div className="flex flex-wrap items-center gap-2" aria-label="Filters">
      <div className="flex items-center gap-1 rounded-md border border-line bg-white px-2 py-1 text-xs">
        <label className="sr-only" htmlFor="f-start">Start date</label>
        <input id="f-start" type="date" value={filters.startDate} min={min} max={max} onChange={(e) => update({ startDate: e.target.value })} className="bg-transparent text-xs" />
        <span className="text-ink-3">→</span>
        <label className="sr-only" htmlFor="f-end">End date</label>
        <input id="f-end" type="date" value={filters.endDate} min={min} max={max} onChange={(e) => update({ endDate: e.target.value })} className="bg-transparent text-xs" />
      </div>
      {max && PRESETS.map((p) => (
        <button key={p.label} onClick={() => update({ startDate: shift(max, (p.days as number) - 1), endDate: max })}
          className="rounded-md border border-line bg-white px-2 py-1.5 text-xs text-ink-2 hover:bg-canvas">{p.label}</button>
      ))}
      {opts.data && (
        <>
          <MultiSelect label="Region" options={opts.data.regions.map((r) => ({ value: r, label: r }))} value={filters.regions} onChange={(v) => update({ regions: v })} />
          <MultiSelect label="Category" options={opts.data.categories.map((r) => ({ value: r, label: r }))} value={filters.categories} onChange={(v) => update({ categories: v })} />
          <MultiSelect label="Segment" options={opts.data.segments.map((r) => ({ value: r, label: r }))} value={filters.segments} onChange={(v) => update({ segments: v })} />
          <MultiSelect label="Channel" options={opts.data.channels.map((c) => ({ value: c.code, label: c.name }))} value={filters.channels} onChange={(v) => update({ channels: v })} />
        </>
      )}
      {n > 0 && (
        <button onClick={reset} className="rounded-md px-2 py-1.5 text-xs font-medium text-brand hover:underline">Reset ({n})</button>
      )}
      {!filters.startDate && !filters.endDate && max && (
        <span className="text-[11px] text-ink-3">Default period: last 90 days of data (to {max})</span>
      )}
    </div>
  );
}
