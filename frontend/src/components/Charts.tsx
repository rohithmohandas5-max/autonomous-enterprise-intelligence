import { useState } from "react";
import {
  Area, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Legend, Line, LineChart, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { AXIS, GRID, SERIES } from "../lib/palette";
import { fmtCompact } from "../lib/format";
import { DataTable, type Column } from "./DataTable";

const axisProps = { stroke: AXIS, tick: { fontSize: 11, fill: AXIS }, tickLine: false, axisLine: { stroke: GRID } };

export interface SeriesDef {
  key: string;
  label: string;
  color?: string;
  dashed?: boolean;
}

type Fmt = (v: unknown) => string;

function TooltipBox({ active, payload, label, fmt, labelFmt }: {
  active?: boolean;
  payload?: { name: string; value: unknown; color: string; dataKey: string }[];
  label?: unknown;
  fmt: Fmt;
  labelFmt?: Fmt;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border border-line bg-white px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-medium text-ink">{labelFmt ? labelFmt(label) : String(label)}</p>
      {payload.filter((p) => p.value !== null && p.value !== undefined && !String(p.dataKey).startsWith("band")).map((p) => (
        <p key={p.dataKey} className="tabular flex items-center gap-2 text-ink-2">
          <span className="inline-block h-2 w-2 rounded-full" style={{ background: p.color }} aria-hidden />
          <span>{p.name}</span>
          <span className="ml-auto pl-3 font-medium text-ink">{fmt(p.value)}</span>
        </p>
      ))}
    </div>
  );
}

/** Line chart over time; one y-axis only. */
export function TimeChart({ data, x, series, yFmt = fmtCompact, xFmt, height = 260, tooltipFmt, referenceX }: {
  data: Record<string, unknown>[];
  x: string;
  series: SeriesDef[];
  yFmt?: Fmt;
  xFmt?: Fmt;
  height?: number;
  tooltipFmt?: Fmt;
  referenceX?: string;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 4 }}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey={x} {...axisProps} tickFormatter={xFmt ? (v) => xFmt(v) : undefined} minTickGap={24} />
        <YAxis {...axisProps} tickFormatter={(v) => yFmt(v)} width={56} />
        <Tooltip content={<TooltipBox fmt={tooltipFmt ?? yFmt} labelFmt={xFmt} />} cursor={{ stroke: AXIS, strokeDasharray: "3 3" }} />
        {series.length > 1 && <Legend iconType="plainline" wrapperStyle={{ fontSize: 11 }} />}
        {referenceX && <ReferenceLine x={referenceX} stroke={AXIS} strokeDasharray="4 4" />}
        {series.map((s, i) => (
          <Line key={s.key} dataKey={s.key} name={s.label} stroke={s.color ?? SERIES[i % SERIES.length]} strokeWidth={2}
            strokeDasharray={s.dashed ? "5 4" : undefined} dot={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "#fff" }}
            connectNulls={false} isAnimationActive={false} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

/** Actual vs predicted with an interval band (forecasts, anomaly expected ranges). */
export function BandChart({ data, x, actualKey, predKey, lowKey, highKey, height = 300, xFmt, yFmt = fmtCompact, predLabel = "Prediction", bandLabel = "80% interval" }: {
  data: Record<string, unknown>[];
  x: string;
  actualKey: string;
  predKey: string;
  lowKey: string;
  highKey: string;
  height?: number;
  xFmt?: Fmt;
  yFmt?: Fmt;
  predLabel?: string;
  bandLabel?: string;
}) {
  const rows = data.map((d) => ({ ...d, band: d[lowKey] != null && d[highKey] != null ? [d[lowKey], d[highKey]] : null }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 4 }}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey={x} {...axisProps} tickFormatter={xFmt ? (v) => xFmt(v) : undefined} minTickGap={32} />
        <YAxis {...axisProps} tickFormatter={(v) => yFmt(v)} width={56} />
        <Tooltip content={<TooltipBox fmt={yFmt} labelFmt={xFmt} />} cursor={{ stroke: AXIS, strokeDasharray: "3 3" }} />
        <Legend iconType="plainline" wrapperStyle={{ fontSize: 11 }} />
        <Area dataKey="band" name={bandLabel} stroke="none" fill={SERIES[6]} fillOpacity={0.16} isAnimationActive={false} />
        <Line dataKey={actualKey} name="Actual" stroke={SERIES[0]} strokeWidth={1.6} dot={false} isAnimationActive={false} />
        <Line dataKey={predKey} name={predLabel} stroke={SERIES[6]} strokeWidth={2} strokeDasharray="5 3" dot={false} isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

/** Horizontal bars for ranked magnitudes; optional click to drill down. Diverging values use red for negatives. */
export function HBar({ data, label, value, fmt = fmtCompact, height, onSelect, color = SERIES[0], diverging = false }: {
  data: Record<string, unknown>[];
  label: string;
  value: string;
  fmt?: Fmt;
  height?: number;
  onSelect?: (label: string) => void;
  color?: string;
  diverging?: boolean;
}) {
  const h = height ?? Math.max(120, data.length * 28 + 24);
  return (
    <ResponsiveContainer width="100%" height={h}>
      <BarChart data={data} layout="vertical" margin={{ top: 0, right: 56, bottom: 0, left: 4 }} barCategoryGap={6}>
        <CartesianGrid stroke={GRID} horizontal={false} />
        <XAxis type="number" {...axisProps} tickFormatter={(v) => fmt(v)} />
        <YAxis type="category" dataKey={label} {...axisProps} width={150} interval={0}
          tickFormatter={(v: string) => (v.length > 24 ? v.slice(0, 23) + "…" : v)} />
        <Tooltip content={<TooltipBox fmt={fmt} />} cursor={{ fill: "rgba(0,0,0,0.04)" }} />
        {diverging && <ReferenceLine x={0} stroke={AXIS} />}
        <Bar dataKey={value} name="Value" radius={[0, 4, 4, 0]} isAnimationActive={false}
          onClick={onSelect ? (d: { payload?: Record<string, unknown> }) => d.payload && onSelect(String(d.payload[label])) : undefined}
          cursor={onSelect ? "pointer" : undefined}
          label={{ position: "right", fontSize: 11, fill: "#555", formatter: (v: unknown) => fmt(v) }}>
          {data.map((d, i) => (
            <Cell key={i} fill={diverging && Number(d[value]) < 0 ? SERIES[7] : color} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Vertical bars over a category/time axis, optionally stacked (2px gaps between segments). */
export function VBar({ data, x, series, stacked = false, height = 260, xFmt, yFmt = fmtCompact }: {
  data: Record<string, unknown>[];
  x: string;
  series: SeriesDef[];
  stacked?: boolean;
  height?: number;
  xFmt?: Fmt;
  yFmt?: Fmt;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 4 }} barGap={2}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey={x} {...axisProps} tickFormatter={xFmt ? (v) => xFmt(v) : undefined} minTickGap={16} />
        <YAxis {...axisProps} tickFormatter={(v) => yFmt(v)} width={56} />
        <Tooltip content={<TooltipBox fmt={yFmt} labelFmt={xFmt} />} cursor={{ fill: "rgba(0,0,0,0.04)" }} />
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 11 }} />}
        {series.map((s, i) => (
          <Bar key={s.key} dataKey={s.key} name={s.label} stackId={stacked ? "s" : undefined} fill={s.color ?? SERIES[i % SERIES.length]}
            stroke="#fff" strokeWidth={stacked ? 1 : 0} radius={stacked ? 0 : [4, 4, 0, 0]} isAnimationActive={false} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Wraps a chart with a "Table" toggle so every chart has an accessible data view. */
export function ChartOrTable<T extends Record<string, unknown>>({ chart, rows, columns, filename }: {
  chart: React.ReactNode;
  rows: T[];
  columns: Column<T>[];
  filename?: string;
}) {
  const [table, setTable] = useState(false);
  return (
    <div>
      <div className="mb-1 flex justify-end">
        <button onClick={() => setTable((t) => !t)} className="text-[11px] font-medium text-brand hover:underline" aria-pressed={table}>
          {table ? "Show chart" : "Show table"}
        </button>
      </div>
      {table ? <DataTable rows={rows} columns={columns} filename={filename} maxHeight={320} /> : chart}
    </div>
  );
}
