import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api, downloadUrl } from "../api/client";
import { useApi } from "../api/hooks";
import { Card, LinkButton, PageHeader, Segmented } from "../components/Card";
import { DataTable } from "../components/DataTable";
import { Badge, Tag } from "../components/Badge";
import { Async, EmptyState, ErrorState, Loading } from "../components/States";

interface AiStatus {
  configured: boolean; model: string | null; message: string | null;
  limits: { timeout_seconds: number; max_rows: number; daily_request_budget?: number; max_requests_per_minute?: number };
}
export interface AiUsage {
  accounting: string; model: string; configured: boolean;
  limits: { daily_request_budget: number; max_requests_per_minute: number; cache_ttl_hours: number; day_boundary: string };
  total_requests: number; requests_today: number; requests_this_month: number; requests_last_minute: number;
  daily_budget_remaining: number; budget_resets_at: string; cooldown_until: string | null;
  input_tokens: number; output_tokens: number; thought_tokens: number; tokens_include_estimates: boolean;
  cached_responses: number; rate_limit_errors: number; failed_requests: number; blocked_by_aeip_limits: number;
}
interface Explanation {
  answer: string; key_findings: { statement: string; evidence: string }[]; hypotheses: string[]; caveats: string[];
  suggested_followups: string[]; grounding: { numbers_checked: number; ungrounded_numbers: string[]; grounded: boolean };
  cached: boolean; provider_requests: number;
}
interface AiErrorDetail { code: string; message: string; retry_at?: string; fallback?: { message: string; suggested_queries: { id: string; title: string; category: string }[] } }
interface QueryResult { columns: string[]; rows: unknown[][]; row_count: number; truncated: boolean; elapsed_ms: number }
interface AskResponse {
  status: "success" | "unanswerable" | "failed" | "rejected";
  message?: string;
  model?: string;
  answer?: string;
  key_findings?: { statement: string; evidence: string }[];
  hypotheses?: string[];
  caveats?: string[];
  suggested_followups?: string[];
  evidence?: { sql: string; approach: string; tables: string[]; result: QueryResult };
  grounding?: { numbers_checked: number; ungrounded_numbers: string[]; grounded: boolean };
  attempts?: { sql: string; error: string }[];
  error?: { code: string; message: string };
  response_id?: string;
  cached?: boolean;
  provider_requests?: number;
}
interface SqlResponse extends Partial<QueryResult> {
  status: "success" | "rejected" | "error";
  executed_sql?: string;
  tables?: string[];
  limit_applied?: boolean;
  error?: { code: string; message: string };
}
interface LibraryQuery { id: string; title: string; category: string; question: string; techniques: string; sql: string }

const EXAMPLES = [
  "Which region had the highest net sales growth in 2025 compared with 2024?",
  "What were the top 5 products by gross profit in the last 90 days of data?",
  "How did the return rate for Electronics change month by month in 2025?",
  "Which acquisition channel brings customers with the highest average lifetime revenue?",
];

export default function Analyst() {
  const [tab, setTab] = useState<"ask" | "sql" | "library">("ask");
  const status = useApi<AiStatus>("/ai/status");
  return (
    <div className="space-y-4">
      <PageHeader title="AI analyst & SQL"
        description="Ask questions in plain English, write read-only SQL, or run the documented SQL analysis library. All SQL — AI-generated or typed — passes the same validator and runs as a read-only database role with a timeout and row limit."
        actions={<Segmented label="Mode" value={tab} onChange={setTab} options={[{ value: "ask", label: "Ask AI" }, { value: "sql", label: "SQL workbench" }, { value: "library", label: "SQL library" }]} />} />
      {tab === "ask" && <Ask status={status.data} />}
      {tab === "sql" && <Workbench />}
      {tab === "library" && <Library />}
    </div>
  );
}

function ResultTable({ r, filename }: { r: QueryResult; filename: string }) {
  const rows = useMemo(() => r.rows.map((row) => Object.fromEntries(r.columns.map((c, i) => [c, row[i]]))), [r]);
  return (
    <div>
      <p className="mb-1 text-[11px] text-ink-3">{r.row_count} row{r.row_count === 1 ? "" : "s"}{r.truncated ? " (truncated at the row limit)" : ""} · {Math.round(r.elapsed_ms)} ms</p>
      <DataTable rows={rows} filename={filename} maxHeight={360} columns={r.columns.map((c) => ({ key: c, label: c }))} />
    </div>
  );
}

function fmtTime(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

/** Short headline per failure code; the API's message gives the detail. */
export const AI_ERROR_TITLES: Record<string, string> = {
  cancelled: "Request cancelled",
  ai_not_configured: "The AI analyst is not configured",
  ai_rate_limited: "Gemini asked AEIP to slow down",
  ai_minute_limit: "Per-minute AI limit reached",
  ai_daily_budget_exhausted: "Daily AI budget used up",
  ai_circuit_open: "AI requests are paused after repeated provider failures",
  ai_provider_unavailable: "Gemini is temporarily unavailable",
  ai_provider_cooling_down: "Gemini was unavailable; retrying shortly",
  ai_provider_error: "Gemini returned an error",
  rate_limited: "Too many requests",
};

export function AiError({ error }: { error: unknown }) {
  const detail = error instanceof ApiError && error.detail && typeof error.detail === "object" ? (error.detail as AiErrorDetail) : null;
  const run = useMutation({ mutationFn: (id: string) => api.post<QueryResult>(`/sql/queries/${id}/run`, {}) });
  if (detail?.code === "cancelled")
    return <p role="status" className="rounded-lg border border-line bg-white p-3 text-sm text-ink-2">Request cancelled. A provider request already sent may still count against the quota.</p>;
  if (!detail?.code) return <ErrorState error={error} />;
  return (
    <div role="alert" className="space-y-2 rounded-lg border border-warning/50 bg-warning/10 p-3 text-sm">
      {AI_ERROR_TITLES[detail.code] && <p className="font-semibold">{AI_ERROR_TITLES[detail.code]}</p>}
      <p className={AI_ERROR_TITLES[detail.code] ? "text-ink-2" : "font-medium"}>{detail.message}</p>
      {detail.retry_at && <p className="text-ink-2">AI questions can resume after {fmtTime(detail.retry_at)}.</p>}
      {detail.fallback && detail.fallback.suggested_queries.length > 0 && (
        <div>
          <p className="text-xs text-ink-2">{detail.fallback.message}</p>
          <ul className="mt-1 space-y-1">
            {detail.fallback.suggested_queries.map((q) => (
              <li key={q.id}><button type="button" onClick={() => run.mutate(q.id)} className="text-xs text-brand hover:underline">Run “{q.title}”</button> <span className="text-[11px] text-ink-3">({q.category})</span></li>
            ))}
          </ul>
          {run.isPending && <Loading />}
          {run.data && <div className="mt-2"><ResultTable r={run.data} filename="fallback_query.csv" /></div>}
        </div>
      )}
    </div>
  );
}

export function UsagePanel() {
  const u = useApi<AiUsage>("/ai/usage");
  return (
    <Card title="AI usage" subtitle="AEIP's own request accounting — not the remaining quota of the Google AI Studio project, which only AI Studio shows.">
      <Async q={u}>
        {(d) => (
          <div className="space-y-2 text-xs">
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
              <dt className="text-ink-3">Requests today</dt><dd>{d.requests_today} / {d.limits.daily_request_budget}</dd>
              <dt className="text-ink-3">Budget remaining</dt><dd>{d.daily_budget_remaining}</dd>
              <dt className="text-ink-3">This month</dt><dd>{d.requests_this_month}</dd>
              <dt className="text-ink-3">All time</dt><dd>{d.total_requests}</dd>
              <dt className="text-ink-3">Input tokens</dt><dd>{d.input_tokens.toLocaleString()}</dd>
              <dt className="text-ink-3">Output tokens</dt><dd>{d.output_tokens.toLocaleString()}{d.thought_tokens ? ` (+${d.thought_tokens.toLocaleString()} thinking)` : ""}</dd>
              <dt className="text-ink-3">Cached answers</dt><dd>{d.cached_responses}</dd>
              <dt className="text-ink-3">Rate-limit / failed</dt><dd>{d.rate_limit_errors} / {d.failed_requests}</dd>
            </dl>
            <p className="text-[11px] text-ink-3">
              Model {d.model} · limits {d.limits.max_requests_per_minute}/min and {d.limits.daily_request_budget}/day (day ends at midnight Pacific, next reset {fmtTime(d.budget_resets_at)}) · cache {d.limits.cache_ttl_hours} h
              {d.tokens_include_estimates ? " · some token counts are estimates" : ""}
            </p>
            {d.cooldown_until && <p className="text-[11px] text-warning">Paused after a provider rate limit until {fmtTime(d.cooldown_until)}.</p>}
          </div>
        )}
      </Async>
    </Card>
  );
}

function Ask({ status }: { status?: AiStatus }) {
  const [q, setQ] = useState("");
  const qc = useQueryClient();
  const refreshUsage = () => qc.invalidateQueries({ queryKey: ["/ai/usage"] });
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);
  const m = useMutation({
    mutationFn: (question: string) => {
      abort.current = new AbortController();
      return api.post<AskResponse>("/ai/ask", { question }, abort.current.signal);
    },
    onSettled: refreshUsage,
  });
  const ex = useMutation({ mutationFn: (id: string) => api.post<Explanation>("/ai/explain", { response_id: id }), onSettled: refreshUsage });
  const disabled = status && !status.configured;
  const r = m.data;
  const ask = (question: string) => { ex.reset(); m.mutate(question); };
  return (
    <div className="space-y-4">
      {disabled && (
        <div role="status" className="rounded-lg border border-warning/50 bg-warning/10 p-3 text-sm">
          <p className="font-medium">The AI analyst is not configured.</p>
          <p className="mt-1 text-ink-2">{status.message} No answers are generated without a model — use the SQL workbench or the SQL library instead.</p>
        </div>
      )}
      <Card title={<span className="flex items-center gap-2">Ask a question {status?.model && <Tag>{status.model}</Tag>}</span>}
        subtitle="One AI request per question: the model proposes a SQL query, the platform validates and runs it read-only, and the summary is computed from the returned rows. Repeated questions are answered from the cache.">
        <form onSubmit={(e) => { e.preventDefault(); if (q.trim() && !m.isPending) ask(q.trim()); }} className="space-y-2">
          <label htmlFor="ai-q" className="sr-only">Question</label>
          <textarea id="ai-q" value={q} onChange={(e) => setQ(e.target.value)} maxLength={1000} rows={3} disabled={disabled}
            placeholder={disabled ? "Configure GEMINI_API_KEY to enable questions" : "e.g. Which categories drove the change in net sales in Europe in March 2025?"}
            className="w-full rounded-md border border-line p-2.5 text-sm disabled:bg-canvas" />
          <div className="flex flex-wrap items-center gap-2">
            <button type="submit" disabled={disabled || m.isPending || !q.trim()} className="rounded-md bg-brand px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">
              {m.isPending ? "Thinking…" : "Ask"}
            </button>
            {m.isPending && (
              <button type="button" onClick={() => abort.current?.abort()} className="rounded-md border border-line px-3 py-1.5 text-xs font-medium hover:bg-canvas">
                Cancel
              </button>
            )}
            {!disabled && EXAMPLES.map((e) => <button type="button" key={e} onClick={() => setQ(e)} className="rounded-full border border-line px-2.5 py-1 text-[11px] text-ink-2 hover:bg-canvas">{e}</button>)}
          </div>
        </form>
      </Card>
      {m.isPending && <Loading label="Generating and validating a query…" />}
      {m.isError && <AiError error={m.error} />}
      {r && r.status !== "success" && (
        <Card title="No answer">
          <p className="text-sm text-ink-2">{r.message ?? r.error?.message}</p>
          {r.attempts?.map((a, i) => <pre key={i} className="mt-2 overflow-auto rounded bg-canvas p-2 text-[11px]">{a.sql}{"\n\n-- "}{a.error}</pre>)}
        </Card>
      )}
      {r && r.status === "success" && (
        <>
          <Card title={<span className="flex flex-wrap items-center gap-2">Answer <Tag>Computed from the query result</Tag>
            {r.cached ? <Badge value="from cache · 0 AI requests" tone="pass" /> : <Badge value={`${r.provider_requests ?? 1} AI request${(r.provider_requests ?? 1) === 1 ? "" : "s"}`} tone="info" />}</span>}>
            <p className="whitespace-pre-wrap text-sm leading-relaxed">{r.answer}</p>
            {r.key_findings && r.key_findings.length > 0 && (
              <ul className="mt-3 space-y-1.5 text-sm">{r.key_findings.map((f, i) => <li key={i}>• {f.statement} <span className="text-xs text-ink-3">— {f.evidence}</span></li>)}</ul>
            )}
            {r.caveats && <ul className="mt-3 list-disc pl-5 text-[11px] text-ink-3">{r.caveats.map((c, i) => <li key={i}>{c}</li>)}</ul>}
            {r.response_id && !ex.data && (
              <div className="mt-3">
                <button type="button" onClick={() => ex.mutate(r.response_id!)} disabled={ex.isPending}
                  className="rounded-md border border-line px-3 py-1.5 text-xs font-medium text-brand hover:bg-canvas disabled:opacity-50">
                  {ex.isPending ? "Explaining…" : "Explain with AI (uses 1 AI request)"}
                </button>
              </div>
            )}
            {ex.isError && <div className="mt-3"><AiError error={ex.error} /></div>}
          </Card>
          {ex.data && (
            <Card title={<span className="flex flex-wrap items-center gap-2">AI explanation <Tag tone="prediction">AI-generated</Tag>{ex.data.grounding.grounded ?
              <Badge value="numbers verified" tone="pass" /> : <Badge value={`unverified: ${ex.data.grounding.ungrounded_numbers.join(", ")}`} tone="warn" />}</span>}>
              <p className="whitespace-pre-wrap text-sm leading-relaxed">{ex.data.answer}</p>
              {ex.data.key_findings.length > 0 && (
                <ul className="mt-3 space-y-1.5 text-sm">{ex.data.key_findings.map((f, i) => <li key={i}>• {f.statement} <span className="text-xs text-ink-3">— {f.evidence}</span></li>)}</ul>
              )}
              {ex.data.hypotheses.length > 0 && (
                <div className="mt-3"><p className="text-xs font-semibold text-ink-2">Hypotheses (to investigate, not established)</p><ul className="list-disc pl-5 text-xs text-ink-2">{ex.data.hypotheses.map((h, i) => <li key={i}>{h}</li>)}</ul></div>
              )}
              <ul className="mt-3 list-disc pl-5 text-[11px] text-ink-3">{ex.data.caveats.map((c, i) => <li key={i}>{c}</li>)}</ul>
              {ex.data.suggested_followups.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-2">{ex.data.suggested_followups.map((s) => <button key={s} onClick={() => setQ(s)} className="rounded-full border border-line px-2.5 py-1 text-[11px] text-brand hover:bg-canvas">{s}</button>)}</div>
              )}
            </Card>
          )}
          <Card title={<span className="flex items-center gap-2">Evidence <Tag tone="prediction">SQL written by AI</Tag></span>} subtitle={r.evidence?.approach}>
            <pre className="mb-3 overflow-auto rounded-md bg-[#0f1720] p-3 text-[11px] text-[#d8e1ec]">{r.evidence?.sql}</pre>
            {r.evidence && <ResultTable r={r.evidence.result} filename="ai_answer_evidence.csv" />}
          </Card>
        </>
      )}
      {!disabled && <UsagePanel />}
    </div>
  );
}

const DEFAULT_SQL = `SELECT region, date_trunc('month', order_date)::date AS month,
       ROUND(SUM(net_sales), 2) AS net_sales
FROM analytics.fact_sales
WHERE is_revenue_order AND order_date >= DATE '2025-01-01'
GROUP BY 1, 2
ORDER BY 2, 1`;

function Workbench() {
  const [sql, setSql] = useState(DEFAULT_SQL);
  const schema = useApi<{ tables: { schema: string; table: string; columns: { name: string; type: string }[] }[] }>("/ai/schema");
  const m = useMutation({ mutationFn: (s: string) => api.post<SqlResponse>("/ai/sql", { sql: s }) });
  const r = m.data;
  return (
    <div className="grid gap-4 xl:grid-cols-4">
      <div className="space-y-4 xl:col-span-3">
        <Card title="Read-only SQL" subtitle="SELECT only, analytics and ml schemas, single statement; a row limit is enforced and long queries are cancelled.">
          <label htmlFor="sql" className="sr-only">SQL</label>
          <textarea id="sql" value={sql} onChange={(e) => setSql(e.target.value)} rows={9} spellCheck={false}
            onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") m.mutate(sql); }}
            className="w-full rounded-md border border-line bg-[#0f1720] p-3 font-mono text-xs text-[#d8e1ec]" />
          <div className="mt-2 flex items-center gap-2">
            <button onClick={() => m.mutate(sql)} disabled={m.isPending} className="rounded-md bg-brand px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-60">{m.isPending ? "Running…" : "Run (Ctrl+Enter)"}</button>
          </div>
        </Card>
        {m.isError && <ErrorState error={m.error} />}
        {r && r.status !== "success" && (
          <div role="alert" className="rounded-lg border border-critical/30 bg-critical/5 p-3 text-sm">
            <p className="font-medium text-critical">{r.status === "rejected" ? "Query rejected by the SQL validator" : "Query failed"} ({r.error?.code})</p>
            <p className="mt-1 text-ink-2">{r.error?.message}</p>
          </div>
        )}
        {r && r.status === "success" && (
          <Card title="Result" subtitle={<>Executed: <code className="text-[11px]">{r.executed_sql}</code></>}>
            <ResultTable r={r as QueryResult} filename="query_result.csv" />
          </Card>
        )}
      </div>
      <Card title="Schema" subtitle="Tables the read-only role can query">
        <Async q={schema}>
          {(d) => (
            <div className="max-h-[560px] space-y-1 overflow-auto text-xs">
              {d.tables.map((t) => (
                <details key={`${t.schema}.${t.table}`}>
                  <summary className="cursor-pointer py-0.5 font-mono text-[11px] hover:text-brand">{t.schema}.{t.table}</summary>
                  <ul className="mb-1 ml-3 font-mono text-[10px] text-ink-3">{t.columns.map((c) => <li key={c.name}>{c.name} <span className="text-ink-3/70">{c.type}</span></li>)}</ul>
                </details>
              ))}
            </div>
          )}
        </Async>
      </Card>
    </div>
  );
}

function Library() {
  const lib = useApi<LibraryQuery[]>("/sql/queries");
  const [sel, setSel] = useState<LibraryQuery | null>(null);
  const [cat, setCat] = useState("");
  const run = useMutation({ mutationFn: (id: string) => api.post<QueryResult & { query: LibraryQuery }>(`/sql/queries/${id}/run`, {}) });
  return (
    <Async q={lib} empty={(d) => d.length === 0}>
      {(d) => {
        const cats = [...new Set(d.map((q) => q.category))].sort();
        const shown = d.filter((q) => !cat || q.category === cat);
        return (
          <div className="grid gap-4 xl:grid-cols-5">
            <Card className="xl:col-span-2" title={`${d.length} documented analyses`} actions={
              <select aria-label="Category" value={cat} onChange={(e) => setCat(e.target.value)} className="rounded-md border border-line px-2 py-1 text-xs">
                <option value="">All categories</option>{cats.map((c) => <option key={c}>{c}</option>)}
              </select>}>
              <ul className="max-h-[640px] divide-y divide-line overflow-auto">
                {shown.map((q) => (
                  <li key={q.id}>
                    <button onClick={() => { setSel(q); run.reset(); }} className={`w-full px-2 py-2 text-left hover:bg-canvas ${sel?.id === q.id ? "bg-brand-soft" : ""}`}>
                      <p className="text-sm font-medium">{q.title}</p>
                      <p className="text-[11px] text-ink-3">{q.category} · {q.question}</p>
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
            <div className="space-y-4 xl:col-span-3">
              {!sel ? <EmptyState title="Select an analysis">Each query answers a documented business question using window functions, CTEs, cohorts and statistical techniques.</EmptyState> : (
                <Card title={sel.title} subtitle={sel.question} actions={<>
                  <button onClick={() => run.mutate(sel.id)} disabled={run.isPending} className="rounded-md bg-brand px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-60">{run.isPending ? "Running…" : "Run"}</button>
                  <LinkButton href={downloadUrl(`/export/sql/${sel.id}.csv`)}>CSV</LinkButton>
                </>}>
                  <p className="mb-2 text-[11px] text-ink-3">Techniques: {sel.techniques}</p>
                  <pre className="max-h-64 overflow-auto rounded-md bg-[#0f1720] p-3 text-[11px] text-[#d8e1ec]">{sel.sql}</pre>
                  <div className="mt-3">
                    {run.isPending && <Loading />}
                    {run.isError && <ErrorState error={run.error} />}
                    {run.data && <ResultTable r={run.data} filename={`${sel.id}.csv`} />}
                  </div>
                </Card>
              )}
            </div>
          </div>
        );
      }}
    </Async>
  );
}
