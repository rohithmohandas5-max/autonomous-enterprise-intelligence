import { useMemo, useState, type ReactNode } from "react";
import clsx from "clsx";

export interface Column<T> {
  key: string;
  label: string;
  render?: (row: T) => ReactNode;
  value?: (row: T) => unknown;
  align?: "left" | "right";
  sortable?: boolean;
}

function toCsv<T extends Record<string, unknown>>(rows: T[], columns: Column<T>[]): string {
  const esc = (v: unknown) => {
    const s = v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [columns.map((c) => esc(c.label)).join(","), ...rows.map((r) => columns.map((c) => esc(c.value ? c.value(r) : r[c.key])).join(","))].join("\n");
}

export function DataTable<T extends Record<string, unknown>>({ rows, columns, maxHeight = 480, filename, onRowClick, selectedKey, rowKey, pageSize = 100 }: {
  rows: T[];
  columns: Column<T>[];
  maxHeight?: number;
  filename?: string;
  onRowClick?: (row: T) => void;
  selectedKey?: string | number | null;
  rowKey?: (row: T) => string | number;
  pageSize?: number;
}) {
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null);
  const [limit, setLimit] = useState(pageSize);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    const get = (r: T) => (col?.value ? col.value(r) : r[sort.key]);
    return [...rows].sort((a, b) => {
      const va = get(a), vb = get(b);
      if (va === vb) return 0;
      if (va === null || va === undefined) return 1;
      if (vb === null || vb === undefined) return -1;
      const na = Number(va), nb = Number(vb);
      if (Number.isFinite(na) && Number.isFinite(nb)) return (na - nb) * sort.dir;
      return String(va).localeCompare(String(vb)) * sort.dir;
    });
  }, [rows, sort, columns]);

  const download = () => {
    const blob = new Blob([toCsv(sorted, columns)], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename ?? "export.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <div>
      {filename && (
        <div className="mb-1 flex justify-end">
          <button onClick={download} className="text-[11px] font-medium text-brand hover:underline">↓ CSV ({rows.length} rows)</button>
        </div>
      )}
      <div className="overflow-auto rounded-md border border-line" style={{ maxHeight }}>
        <table className="w-full border-collapse text-xs">
          <thead className="sticky top-0 z-10 bg-canvas">
            <tr>
              {columns.map((c) => (
                <th key={c.key} scope="col"
                  className={clsx("whitespace-nowrap border-b border-line px-2.5 py-2 font-semibold text-ink-2", c.align === "right" ? "text-right" : "text-left")}
                  aria-sort={sort?.key === c.key ? (sort.dir === 1 ? "ascending" : "descending") : undefined}>
                  {c.sortable === false ? c.label : (
                    <button className="inline-flex items-center gap-1 hover:text-ink"
                      onClick={() => setSort((s) => (s?.key === c.key ? { key: c.key, dir: s.dir === 1 ? -1 : 1 } : { key: c.key, dir: -1 }))}>
                      {c.label}
                      <span aria-hidden className="text-ink-3">{sort?.key === c.key ? (sort.dir === 1 ? "▲" : "▼") : "↕"}</span>
                    </button>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.slice(0, limit).map((r, i) => {
              const k = rowKey ? rowKey(r) : i;
              return (
                <tr key={k} onClick={onRowClick ? () => onRowClick(r) : undefined}
                  className={clsx("border-b border-line/70 last:border-0", onRowClick && "cursor-pointer hover:bg-brand-soft/50", selectedKey !== undefined && selectedKey === k && "bg-brand-soft")}>
                  {columns.map((c) => (
                    <td key={c.key} className={clsx("px-2.5 py-1.5 align-top", c.align === "right" && "tabular text-right")}>
                      {c.render ? c.render(r) : formatCell(r[c.key])}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
        {rows.length === 0 && <p className="p-4 text-center text-xs text-ink-3">No rows.</p>}
      </div>
      {sorted.length > limit && (
        <button onClick={() => setLimit((l) => l + pageSize)} className="mt-2 text-xs font-medium text-brand hover:underline">
          Show more ({sorted.length - limit} remaining)
        </button>
      )}
    </div>
  );
}

function formatCell(v: unknown): ReactNode {
  if (v === null || v === undefined) return <span className="text-ink-3">—</span>;
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("en-US") : v.toLocaleString("en-US", { maximumFractionDigits: 3 });
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "object") return <code className="text-[10px]">{JSON.stringify(v)}</code>;
  return String(v);
}
