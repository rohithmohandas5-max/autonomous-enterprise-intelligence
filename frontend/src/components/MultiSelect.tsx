import { useEffect, useRef, useState } from "react";
import clsx from "clsx";

export function MultiSelect({ label, options, value, onChange }: {
  label: string;
  options: { value: string; label: string }[];
  value: string[];
  onChange: (v: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const toggle = (v: string) => onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v]);
  const summary = value.length === 0 ? "All" : value.length === 1 ? options.find((o) => o.value === value[0])?.label ?? value[0] : `${value.length} selected`;
  return (
    <div className="relative" ref={ref}>
      <button type="button" onClick={() => setOpen((o) => !o)} aria-haspopup="listbox" aria-expanded={open}
        className={clsx("flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs", value.length ? "border-brand/40 bg-brand-soft text-brand" : "border-line bg-white text-ink-2")}>
        <span className="text-ink-3">{label}:</span>
        <span className="max-w-[140px] truncate font-medium">{summary}</span>
        <span aria-hidden className="text-ink-3">▾</span>
      </button>
      {open && (
        <div role="listbox" aria-multiselectable className="absolute z-30 mt-1 max-h-72 w-56 overflow-auto rounded-md border border-line bg-white p-1 shadow-lg">
          {options.map((o) => (
            <label key={o.value} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-xs hover:bg-canvas">
              <input type="checkbox" checked={value.includes(o.value)} onChange={() => toggle(o.value)} className="accent-brand" />
              {o.label}
            </label>
          ))}
          {value.length > 0 && (
            <button onClick={() => onChange([])} className="mt-1 w-full rounded px-2 py-1 text-left text-xs text-brand hover:bg-canvas">Clear</button>
          )}
        </div>
      )}
    </div>
  );
}
