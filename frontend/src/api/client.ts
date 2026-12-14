import type { Filters } from "../lib/filters";

export const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "/api/v1";

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

function messageFrom(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) return String((detail as { message: unknown }).message);
  if (Array.isArray(detail)) return detail.map((d) => (typeof d === "string" ? d : (d as { msg?: string }).msg ?? "")).join("; ");
  return `Request failed (HTTP ${status})`;
}

/** Event fired when the API answers 401: the session is missing or has expired. */
export const UNAUTHORIZED_EVENT = "aeip:unauthorized";

/** The CSRF token the API set at sign-in (cookie readable by this origin only). */
export function csrfToken(): string | null {
  const m = document.cookie.match(/(?:^|;\s*)aeip_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : null;
}

/** Machine-readable error code from an API error body ({detail: {code, message}}), if any. */
export function errorCode(err: unknown): string | undefined {
  if (err instanceof ApiError && err.detail && typeof err.detail === "object" && "code" in err.detail)
    return String((err.detail as { code: unknown }).code);
  return undefined;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const headers: Record<string, string> = { "Content-Type": "application/json", ...((init?.headers as Record<string, string>) ?? {}) };
  if (method !== "GET" && method !== "HEAD") {
    const token = csrfToken();
    if (token) headers["X-CSRF-Token"] = token;
  }
  let res: Response;
  try {
    res = await fetch(API_BASE + path, { ...init, method, headers, credentials: "same-origin" });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw new ApiError(0, "The request was cancelled.", { code: "cancelled" });
    throw new ApiError(0, "Cannot reach the API. Check that the backend is running.");
  }
  if (!res.ok) {
    let detail: unknown = undefined;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* non-JSON error body */
    }
    if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    throw new ApiError(res.status, messageFrom(detail, res.status), detail);
  }
  return (await res.json()) as T;
}

export const api = {
  get: <T,>(path: string, signal?: AbortSignal) => request<T>(path, { signal }),
  post: <T,>(path: string, body: unknown, signal?: AbortSignal) =>
    request<T>(path, { method: "POST", body: JSON.stringify(body ?? {}), signal }),
  patch: <T,>(path: string, body: unknown) => request<T>(path, { method: "PATCH", body: JSON.stringify(body ?? {}) }),
};

export function qs(params: Record<string, unknown>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => p.append(k, String(x)));
    else p.append(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

export function filterParams(f: Filters): Record<string, unknown> {
  return {
    start_date: f.startDate || undefined,
    end_date: f.endDate || undefined,
    regions: f.regions,
    categories: f.categories,
    segments: f.segments,
    channels: f.channels,
  };
}

export function downloadUrl(path: string): string {
  return API_BASE + path;
}
