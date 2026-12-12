export type Unit = "currency" | "percent" | "count" | "ratio" | "days" | "number" | string;

const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const int = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const dec = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

export function num(v: unknown): number | null {
  if (v === null || v === undefined || v === "") return null;
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : null;
}

export function fmtMoney(v: unknown, opts: { compact?: boolean } = {}): string {
  const n = num(v);
  if (n === null) return "—";
  if (opts.compact && Math.abs(n) >= 10000) return "$" + compact.format(n);
  return (n < 0 ? "-$" : "$") + int.format(Math.abs(n));
}
export function fmtPct(v: unknown, digits = 1): string {
  const n = num(v);
  return n === null ? "—" : `${(n * 100).toFixed(digits)}%`;
}
export function fmtSignedPct(v: unknown, digits = 1): string {
  const n = num(v);
  return n === null ? "—" : `${n >= 0 ? "+" : ""}${(n * 100).toFixed(digits)}%`;
}
export function fmtPts(v: unknown): string {
  const n = num(v);
  return n === null ? "—" : `${n >= 0 ? "+" : ""}${(n * 100).toFixed(1)} pts`;
}
export function fmtInt(v: unknown): string {
  const n = num(v);
  return n === null ? "—" : int.format(n);
}
export function fmtNum(v: unknown): string {
  const n = num(v);
  return n === null ? "—" : dec.format(n);
}
export function fmtCompact(v: unknown): string {
  const n = num(v);
  return n === null ? "—" : compact.format(n);
}
export function fmtUnit(v: unknown, unit: Unit, compactMoney = false): string {
  switch (unit) {
    case "currency":
      return fmtMoney(v, { compact: compactMoney });
    case "percent":
      return fmtPct(v);
    case "count":
      return fmtInt(v);
    case "days":
      return num(v) === null ? "—" : `${fmtNum(v)} d`;
    default:
      return fmtNum(v);
  }
}
export function fmtDate(v: unknown): string {
  if (!v) return "—";
  const s = String(v);
  return s.length >= 10 ? s.slice(0, 10) : s;
}
export function fmtMonth(v: unknown): string {
  if (!v) return "";
  const d = new Date(String(v).slice(0, 10) + "T00:00:00");
  return d.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
}
export function titleCase(s: string): string {
  return s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}
