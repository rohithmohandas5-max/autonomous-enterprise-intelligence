import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { ApiError } from "../api/client";

export function Loading({ label = "Loading…", height = 160 }: { label?: string; height?: number }) {
  return (
    <div role="status" aria-live="polite" className="flex items-center justify-center gap-3 text-sm text-ink-3" style={{ minHeight: height }}>
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-brand" aria-hidden />
      {label}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const msg = error instanceof ApiError ? error.message : error instanceof Error ? error.message : "Something went wrong.";
  const status = error instanceof ApiError ? error.status : undefined;
  return (
    <div role="alert" className="rounded-lg border border-critical/30 bg-critical/5 p-4 text-sm">
      <p className="font-medium text-critical">⚠ Could not load this data{status ? ` (HTTP ${status})` : ""}</p>
      <p className="mt-1 text-ink-2">{msg}</p>
      {onRetry && (
        <button onClick={onRetry} className="mt-3 rounded-md border border-line bg-white px-3 py-1 text-xs font-medium hover:bg-canvas">
          Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title = "No data", children }: { title?: string; children?: ReactNode }) {
  return (
    <div className="flex min-h-[120px] flex-col items-center justify-center rounded-lg border border-dashed border-line p-6 text-center text-sm text-ink-3">
      <p className="font-medium text-ink-2">{title}</p>
      {children && <div className="mt-1 max-w-md">{children}</div>}
    </div>
  );
}

/** Renders loading / error / data for a react-query result. */
export function Async<T>({ q, children, height, empty }: {
  q: UseQueryResult<T>;
  children: (data: T) => ReactNode;
  height?: number;
  empty?: (data: T) => boolean;
}) {
  if (q.isPending) return <Loading height={height} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (empty && empty(q.data)) return <EmptyState title="No data for the current filters">Try widening the date range or clearing filters.</EmptyState>;
  return <>{children(q.data)}</>;
}
