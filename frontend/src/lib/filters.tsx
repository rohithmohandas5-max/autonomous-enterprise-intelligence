import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";

export interface Filters {
  startDate: string;
  endDate: string;
  regions: string[];
  categories: string[];
  segments: string[];
  channels: string[];
}

export const EMPTY_FILTERS: Filters = { startDate: "", endDate: "", regions: [], categories: [], segments: [], channels: [] };

interface Ctx {
  filters: Filters;
  setFilters: (f: Filters) => void;
  update: (patch: Partial<Filters>) => void;
  reset: () => void;
}

const FilterContext = createContext<Ctx | null>(null);

const KEYS: Record<keyof Filters, string> = {
  startDate: "start", endDate: "end", regions: "region", categories: "category", segments: "segment", channels: "channel",
};

function fromParams(p: URLSearchParams): Filters {
  return {
    startDate: p.get(KEYS.startDate) ?? "",
    endDate: p.get(KEYS.endDate) ?? "",
    regions: p.getAll(KEYS.regions),
    categories: p.getAll(KEYS.categories),
    segments: p.getAll(KEYS.segments),
    channels: p.getAll(KEYS.channels),
  };
}

/** Filters live in the URL so views are shareable and survive reloads. */
export function FilterProvider({ children }: { children: ReactNode }) {
  const [params, setParams] = useSearchParams();
  const [, force] = useState(0);
  const filters = useMemo(() => fromParams(params), [params]);
  const setFilters = useCallback(
    (f: Filters) => {
      const next = new URLSearchParams();
      if (f.startDate) next.set(KEYS.startDate, f.startDate);
      if (f.endDate) next.set(KEYS.endDate, f.endDate);
      (["regions", "categories", "segments", "channels"] as const).forEach((k) => f[k].forEach((v) => next.append(KEYS[k], v)));
      setParams(next, { replace: true });
      force((x) => x + 1);
    },
    [setParams],
  );
  const update = useCallback((patch: Partial<Filters>) => setFilters({ ...filters, ...patch }), [filters, setFilters]);
  const reset = useCallback(() => setFilters(EMPTY_FILTERS), [setFilters]);
  return <FilterContext.Provider value={{ filters, setFilters, update, reset }}>{children}</FilterContext.Provider>;
}

export function useFilters(): Ctx {
  const ctx = useContext(FilterContext);
  if (!ctx) throw new Error("useFilters must be used inside FilterProvider");
  return ctx;
}

export function activeFilterCount(f: Filters): number {
  return (f.startDate ? 1 : 0) + (f.endDate ? 1 : 0) + f.regions.length + f.categories.length + f.segments.length + f.channels.length;
}
