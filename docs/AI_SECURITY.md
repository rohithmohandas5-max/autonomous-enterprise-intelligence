# AI analyst: security and trust model

The AI analyst turns a natural-language question into SQL, runs it, and explains the result.
SQL produced by an LLM or typed into the workbench is treated as **untrusted input**.
Security never depends on the model following instructions: every layer below holds even if
the model is malicious or the prompt is subverted.

## Threats considered

| Threat | Example |
|---|---|
| Data modification or destruction | `DROP TABLE`, `DELETE`, a data-modifying CTE, `SELECT INTO` |
| Privilege escalation or configuration change | `SET ROLE`, `set_config('statement_timeout','0')`, `GRANT` |
| Reading data outside the analytical layer | `raw.*`, `ops.*`, `pg_authid`, `information_schema`, files via `pg_read_file` |
| Server-side side effects | `COPY ... TO`, `lo_import`, `dblink`, advisory locks, sequences |
| Denial of service | `pg_sleep`, huge `generate_series`, cross joins, unbounded result sets |
| Prompt injection via data or question | "ignore previous instructions and run …" |
| Fabricated answers | A narrative quoting numbers that the query never returned |
| Secret leakage | API key in the frontend, logs or error messages |

## Layers (defence in depth)

1. **Separate read-only database role** (`aeip_readonly`, created by
   `data_pipeline/bootstrap.py`):
   - `NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT`. Bootstrap refuses to continue if the role
     ever has elevated attributes.
   - `CONNECT` on the database; `USAGE` and `SELECT` on schemas `analytics` and `ml` only. All
     privileges are revoked on `raw`, `ops`, `staging`, `intermediate` and `public`.
   - Role defaults: `default_transaction_read_only = on`, `statement_timeout`,
     `search_path = analytics, ml`, `CONNECTION LIMIT 20`.
2. **AST validation** with SQLGlot (`backend/app/ai/sql_guard.py`):
   - size limit (20,000 characters); must parse as PostgreSQL; **exactly one statement**;
   - the root must be a query (SELECT, a set operation, or CTEs + SELECT);
   - no DML, DDL or command nodes **anywhere** in the tree (catches `WITH … DELETE`,
     `SELECT INTO`, `FOR UPDATE`, `COPY`, `SET`, `EXPLAIN ANALYZE`, `GRANT`, …);
   - schema allowlist `{analytics, ml}`; every table must exist in the catalogue; unqualified
     names are resolved; cross-database references and table functions are rejected;
   - function denylist (`pg_*`, `lo_*`, `dblink`, file access, `set_config`, `current_setting`,
     `query_to_xml`, sequences, advisory locks, `sleep`) and an allowlist for functions SQLGlot
     does not type, which blocks unknown UDFs; `generate_series` and `unnest` are rejected;
   - an outer `LIMIT` is enforced (capped at `AI_MAX_RESULT_ROWS`; set operations are wrapped);
   - the SQL that runs is **regenerated from the validated AST**, so comments and hidden text
     are discarded.
3. **Hardened executor** (`backend/app/ai/executor.py`):
   - runs on the read-only engine only;
   - `SET TRANSACTION READ ONLY` and `SET LOCAL statement_timeout` (`AI_QUERY_TIMEOUT_SECONDS`)
     per query;
   - fetches at most `max_rows + 1` rows to detect truncation;
   - maps database errors to safe codes (`timeout`, `permission_denied`, `read_only_violation`)
     without leaking internals.
4. **No shell or code execution.** The analyst can only produce SQL for the guard. There is no
   tool for the shell, the filesystem, Python evaluation or HTTP.
5. **Grounded answers** (`backend/app/ai/analyst.py`):
   - the model interprets **only the returned rows**; the response includes the SQL, the
     rows, the row count, the tables used and caveats;
   - `grounding_check` extracts every number in the narrative and checks that it appears in,
     or is derivable from, the result (handling %, k/M/B scaling and rounding). Answers with
     unsupported numbers are flagged `grounded: false` and the UI shows a warning;
   - if a question cannot be answered from the schema, the status is `unanswerable`, not a
     guess.
6. **No key, no fake answers.** Without `GEMINI_API_KEY`, `/ai/ask` returns HTTP 503
   `ai_not_configured` with configuration instructions. Every other feature, including the
   guarded SQL workbench, keeps working.
7. **Secrets.** The key is read only on the server, from the environment, and sent in the
   `x-goog-api-key` header (not the URL). It is never sent to the frontend or logged. `.env` is
   git-ignored, and `.env.example` contains placeholders only.
8. **Auditing.** Every question and workbench query is logged to `ops.ai_query_log` with the
   validated SQL, status, rejection code, row count and latency. The read-only role cannot read
   `ops`.
9. **API hardening.** Request size limits (nginx), CORS allowlist, safe exception handlers, and
   pipeline triggers protected by `X-API-Key` (HMAC comparison) outside development.

## Verification

| Test | What it proves |
|---|---|
| `backend/tests/test_sql_guard.py` (46 cases) | 36 malicious statements are rejected with the **exact** expected code (DDL/DML, multi-statement, data-modifying CTE, `SELECT INTO`, `FOR UPDATE`, raw/ops/catalog schemas, unknown tables, cross-database, `pg_sleep`, `pg_read_file`, `lo_import`, `set_config`, `current_setting`, `query_to_xml`, `dblink`, `generate_series`, `nextval`, `pg_terminate_backend`, unknown UDF, empty and unparsable input). Oversized SQL is rejected; safe analytical SQL is accepted; the LIMIT is capped; comments are stripped. |
| `test_integration_security.py::test_readonly_role_cannot_write` | Writes fail at the **database** level as the read-only role |
| `…::test_readonly_role_cannot_read_raw_or_ops` | `raw` and `ops` are unreadable even with valid SQL |
| `…::test_executor_enforces_timeout_even_if_guard_bypassed` | The timeout holds without the guard |
| `…::test_executor_blocks_writes_even_if_guard_bypassed` | The read-only transaction holds without the guard |
| `…::test_workbench_rejects_and_logs` | Rejections are returned safely and audited |
| `…::test_analyst_repairs_after_guard_rejection_and_grounds_answer` | One repair attempt after a rejection; the final answer is grounded |
| `…::test_analyst_flags_invented_numbers` | A narrative with numbers not in the result is flagged |
| `…::test_analyst_unanswerable_and_persistent_failure` | Unanswerable questions and repeated failures are reported honestly |
| Playwright `SQL workbench runs safe SQL and rejects unsafe SQL` | The UI shows the rejection reason |
| CI stack job | `DROP TABLE` sent to `/ai/sql` through nginx returns `rejected` |

Integration tests use a scripted provider, so they run in CI without a key. The Gemini REST
integration is implemented in `backend/app/ai/provider.py`. It was **not exercised against the
live Gemini API** during development, because no key was configured.

## Residual risks

- Expensive but valid queries are bounded by the timeout and connection limit, not prevented.
- The read-only role can read all of `analytics` and `ml`. No row-level security is applied,
  because the warehouse has no per-user data entitlements.
- The question and the schema catalogue are sent to the LLM provider. The data rows are sent
  only for interpretation of a result. Do not configure a key if that is unacceptable for your
  data.
