import { useQuery } from "@tanstack/react-query";
import { api, filterParams, qs } from "./client";
import { useFilters, type Filters } from "../lib/filters";

export interface FilterOptions {
  date_range: { min: string; max: string };
  regions: string[];
  categories: string[];
  segments: string[];
  channels: { code: string; name: string }[];
}

export function useFilterOptions() {
  return useQuery({ queryKey: ["filter-options"], queryFn: () => api.get<FilterOptions>("/meta/filters"), staleTime: 10 * 60_000 });
}

/** GET an endpoint with the global filters appended. */
export function useFiltered<T>(path: string, extra: Record<string, unknown> = {}, opts: { enabled?: boolean; filters?: Filters } = {}) {
  const { filters } = useFilters();
  const f = opts.filters ?? filters;
  const url = path + qs({ ...filterParams(f), ...extra });
  return useQuery({ queryKey: [url], queryFn: () => api.get<T>(url), enabled: opts.enabled ?? true });
}

export function useApi<T>(path: string, extra: Record<string, unknown> = {}, enabled = true) {
  const url = path + qs(extra);
  return useQuery({ queryKey: [url], queryFn: () => api.get<T>(url), enabled });
}
