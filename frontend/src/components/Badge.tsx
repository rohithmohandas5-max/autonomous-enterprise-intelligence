import clsx from "clsx";

const SEVERITY: Record<string, { icon: string; cls: string }> = {
  critical: { icon: "■", cls: "bg-critical/10 text-critical border-critical/30" },
  high: { icon: "▲", cls: "bg-serious/15 text-[#a4461b] border-serious/40" },
  medium: { icon: "●", cls: "bg-warning/20 text-[#7a5600] border-warning/50" },
  low: { icon: "○", cls: "bg-canvas text-ink-2 border-line" },
  pass: { icon: "✓", cls: "bg-good/10 text-good-text border-good/30" },
  success: { icon: "✓", cls: "bg-good/10 text-good-text border-good/30" },
  warn: { icon: "!", cls: "bg-warning/20 text-[#7a5600] border-warning/50" },
  fail: { icon: "✕", cls: "bg-critical/10 text-critical border-critical/30" },
  failed: { icon: "✕", cls: "bg-critical/10 text-critical border-critical/30" },
  running: { icon: "↻", cls: "bg-brand-soft text-brand border-brand/30" },
};

/** Status is never colour alone: every badge carries an icon and a text label. */
export function Badge({ value, className, tone }: { value: string; className?: string; tone?: string }) {
  const s = SEVERITY[(tone ?? value)?.toLowerCase()] ?? { icon: "•", cls: "bg-canvas text-ink-2 border-line" };
  return (
    <span className={clsx("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium", s.cls, className)}>
      <span aria-hidden>{s.icon}</span>
      {value}
    </span>
  );
}

export function Tag({ children, tone = "neutral" }: { children: React.ReactNode; tone?: "neutral" | "prediction" | "hypothetical" | "synthetic" }) {
  const cls = {
    neutral: "bg-canvas text-ink-2 border-line",
    prediction: "bg-[#efeafd] text-[#4b35a8] border-[#cfc4f6]",
    hypothetical: "bg-[#fff1e8] text-[#9a4316] border-[#f8cdb3]",
    synthetic: "bg-[#fff8e1] text-[#7a5600] border-[#f5dc95]",
  }[tone];
  return <span className={clsx("inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide", cls)}>{children}</span>;
}
