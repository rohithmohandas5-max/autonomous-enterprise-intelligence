import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import userEvent from "@testing-library/user-event";
import Analyst from "../pages/Analyst";

function mockFetch(routes: Record<string, unknown>) {
  return vi.fn(async (url: string, init?: RequestInit) => {
    const key = Object.keys(routes).find((k) => url.includes(k));
    const body = key ? routes[key] : { detail: "not found" };
    const payload = typeof body === "function" ? (body as (i?: RequestInit) => unknown)(init) : body;
    return new Response(JSON.stringify(payload), { status: key ? 200 : 404, headers: { "Content-Type": "application/json" } });
  });
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}><MemoryRouter><Analyst /></MemoryRouter></QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("AI analyst page", () => {
  it("explains configuration and disables questions when no key is set (no fake answers)", async () => {
    vi.stubGlobal("fetch", mockFetch({
      "/ai/status": { configured: false, model: null, message: "Natural-language questions need GEMINI_API_KEY.", limits: { timeout_seconds: 10, max_rows: 500 } },
    }));
    renderPage();
    expect(await screen.findByText("The AI analyst is not configured.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Question" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Ask" })).toBeDisabled();
  });

  it("shows validator rejections from the SQL workbench", async () => {
    vi.stubGlobal("fetch", mockFetch({
      "/ai/status": { configured: false, model: null, message: "", limits: { timeout_seconds: 10, max_rows: 500 } },
      "/ai/schema": { tables: [{ schema: "analytics", table: "fact_sales", columns: [{ name: "net_sales", type: "numeric" }] }] },
      "/ai/sql": { status: "rejected", error: { code: "forbidden_schema", message: "Schema 'raw' is not accessible" } },
    }));
    renderPage();
    await userEvent.click(screen.getByRole("radio", { name: "SQL workbench" }));
    await userEvent.click(screen.getByRole("button", { name: /Run/ }));
    expect(await screen.findByText(/Query rejected by the SQL validator/)).toBeInTheDocument();
    expect(screen.getByText("Schema 'raw' is not accessible")).toBeInTheDocument();
  });
});
