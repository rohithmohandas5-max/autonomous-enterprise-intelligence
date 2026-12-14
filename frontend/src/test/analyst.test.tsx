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

  it("answers with one request, offers an explicit AI explanation and shows AEIP usage", async () => {
    const calls: string[] = [];
    const routes: Record<string, unknown> = {
      "/ai/status": { configured: true, model: "gemini-3.5-flash-lite", message: null, limits: { timeout_seconds: 10, max_rows: 500 } },
      "/ai/usage": { accounting: "AEIP's own request accounting.", model: "gemini-3.5-flash-lite", configured: true,
        limits: { daily_request_budget: 400, max_requests_per_minute: 10, cache_ttl_hours: 24, day_boundary: "midnight America/Los_Angeles" },
        total_requests: 1, requests_today: 1, requests_this_month: 1, requests_last_minute: 1, daily_budget_remaining: 399,
        budget_resets_at: "2026-12-15T08:00:00Z", cooldown_until: null, input_tokens: 900, output_tokens: 80, thought_tokens: 0,
        tokens_include_estimates: false, cached_responses: 0, rate_limit_errors: 0, failed_requests: 0, blocked_by_aeip_limits: 0 },
      "/ai/ask": { status: "success", model: "gemini-3.5-flash-lite", answer: "Result: region = Europe; growth = 0.12.", response_id: "a".repeat(64),
        cached: false, provider_requests: 1, key_findings: [], caveats: ["Data is synthetic demonstration data."],
        evidence: { sql: "SELECT 1", approach: "growth by region", tables: ["analytics.fact_sales"], result: { columns: ["region"], rows: [["Europe"]], row_count: 1, truncated: false, elapsed_ms: 3 } },
        grounding: { numbers_checked: 1, ungrounded_numbers: [], grounded: true } },
      "/ai/explain": { answer: "Europe grew fastest.", key_findings: [], hypotheses: [], caveats: ["Written by an AI model"], suggested_followups: [],
        grounding: { numbers_checked: 0, ungrounded_numbers: [], grounded: true }, cached: false, provider_requests: 1 },
    };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      calls.push(url);
      const key = Object.keys(routes).find((k) => url.includes(k));
      return new Response(JSON.stringify(key ? routes[key] : {}), { status: key ? 200 : 404, headers: { "Content-Type": "application/json" } });
    }));
    renderPage();
    expect(await screen.findByText(/Requests today/)).toBeInTheDocument();
    expect(calls.some((c) => c.includes("/ai/ask"))).toBe(false); // opening the page never calls the model
    await userEvent.type(screen.getByRole("textbox", { name: "Question" }), "Which region grew fastest?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText("Result: region = Europe; growth = 0.12.")).toBeInTheDocument();
    expect(screen.getByText("1 AI request")).toBeInTheDocument();
    expect(calls.filter((c) => c.includes("/ai/explain"))).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: /Explain with AI/ }));
    expect(await screen.findByText("Europe grew fastest.")).toBeInTheDocument();
    expect(calls.filter((c) => c.includes("/ai/explain"))).toHaveLength(1);
  });

  it("shows when AI questions resume after a rate limit and offers library fallbacks", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.includes("/ai/ask"))
        return new Response(JSON.stringify({ detail: { code: "ai_daily_budget_exhausted", message: "AEIP's daily AI budget of 400 requests is used up.",
          retry_at: "2026-12-15T08:00:00+00:00", fallback: { message: "Related analyses from the SQL library run without the AI model.",
            suggested_queries: [{ id: "geo_region_scorecard", title: "Region scorecard", category: "geography" }] } } }),
          { status: 429, headers: { "Content-Type": "application/json" } });
      const body = url.includes("/ai/status") ? { configured: true, model: "m", message: null, limits: { timeout_seconds: 10, max_rows: 500 } } : {};
      return new Response(JSON.stringify(body), { status: url.includes("/ai/status") ? 200 : 503, headers: { "Content-Type": "application/json" } });
    }));
    renderPage();
    await userEvent.type(await screen.findByRole("textbox", { name: "Question" }), "Which region grew fastest?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText(/daily AI budget of 400 requests is used up/)).toBeInTheDocument();
    expect(screen.getByText(/AI questions can resume after/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Region scorecard/ })).toBeInTheDocument();
  });
});

describe("AI failure messages", () => {
  it("names the circuit-breaker pause and offers library fallbacks", async () => {
    const { AiError } = await import("../pages/Analyst");
    const { ApiError } = await import("../api/client");
    const qc = new QueryClient();
    const err = new ApiError(503, "paused", {
      code: "ai_circuit_open", message: "The Gemini API failed repeatedly.", retry_at: "2026-12-15T10:00:00Z",
      fallback: { message: "Related analyses run without the AI model.", suggested_queries: [{ id: "q1", title: "Revenue by region", category: "revenue" }] },
    });
    render(<QueryClientProvider client={qc}><AiError error={err} /></QueryClientProvider>);
    expect(screen.getByText("AI requests are paused after repeated provider failures")).toBeInTheDocument();
    expect(screen.getByText(/Run “Revenue by region”/)).toBeInTheDocument();
  });

  it("reports a cancelled request without alarming the user", async () => {
    const { AiError } = await import("../pages/Analyst");
    const { ApiError } = await import("../api/client");
    render(<QueryClientProvider client={new QueryClient()}><AiError error={new ApiError(0, "cancelled", { code: "cancelled" })} /></QueryClientProvider>);
    expect(screen.getByRole("status")).toHaveTextContent("Request cancelled");
  });
});
