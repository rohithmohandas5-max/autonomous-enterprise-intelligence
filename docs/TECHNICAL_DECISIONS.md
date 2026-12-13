# Technical decisions

Short decision records: context, decision, consequences.

### TD-01 Synthetic, causal data instead of a public dataset
**Context:** No redistributable public dataset covers sales, customers, marketing, inventory and
fulfilment for one business, and none has ground truth for anomalies.
**Decision:** A seeded generator that simulates causal mechanisms and injects six documented
events and counted defects.
**Consequences:** Anomaly detection and RCA can be validated against known truth. Model accuracy
is optimistic compared with real data. The data is labelled SYNTHETIC everywhere.

### TD-02 PostgreSQL + dbt star schema
**Decision:** Alembic owns the `raw`, `ops` and `ml` schemas; dbt owns `analytics`. Primary and
foreign keys are created as real constraints by post-hooks.
**Consequences:** The BI and AI layers query a clean, constrained model, and a broken
relationship fails the build. dbt rebuilds tables with CASCADE, so constraints are re-created on
every build (handled in `macros/constraints.sql`).

### TD-03 Truncate-and-load raw with `COPY`, inside one transaction per run
**Decision:** Full refresh rather than incremental loading.
**Consequences:** Simple and idempotent; loading takes seconds at this data size. For larger
volumes, switch to incremental loading keyed on `max_event_date` (already recorded per load).

### TD-04 Quarantine instead of drop
**Decision:** Pandera rules and referential checks move failing rows to `ops.quarantine_records`
with the rule and reason; the counts appear on the Data Quality page.
**Consequences:** Nothing is lost silently, and data-quality debt is visible.

### TD-05 Pipeline runner independent of Prefect
**Decision:** `run_pipeline()` is plain Python and records state in `ops.pipeline_runs`. The
Prefect flow wraps the same step functions as tasks.
**Consequences:** The container, the CLI, CI and the API trigger all work without a Prefect
server. Prefect adds retries, scheduling and a UI when it is wanted.

### TD-06 Forecasting: transparent regression over black-box models
**Decision:** Compare calendar regression, Holt-Winters and two seasonal-naive baselines using a
rolling-origin backtest; select the model by MAPE.
**Consequences:** Interpretable effects, interval coverage close to nominal, and fast refreshes
(seconds). No gradient-boosted or deep forecaster was tried; with about 4 years of daily data,
the backtest gives no sign that one is needed.

### TD-07 Churn defined by 90-day inactivity with out-of-time evaluation
**Decision:** An explicit label (no revenue order in (T, T+90]), point-in-time features and a
leakage test.
**Consequences:** Honest metrics. The proxy label treats long-gap buyers as churned.

### TD-08 Anomalies: regression residuals + MAD + episodes; binomial tests for rates
**Decision:** Robust z-scores on seasonality-adjusted residuals; weekly grain for noisy segments;
a Benjamini–Hochberg-corrected binomial test for return rates.
**Consequences:** Few false alarms from seasonality, and recovery of the injected events. Severity
thresholds are heuristics and are documented.

### TD-09 AI analyst safety does not rely on the LLM
**Decision:** Read-only role + SQLGlot AST guard + read-only transaction + timeout + row cap +
grounding check + audit log. The provider is behind an interface. The Gemini call uses REST via
httpx, with a structured JSON response schema.
**Consequences:** It is safe even with a compromised model, and testable without a key (a
scripted provider is used in tests). Adding another provider means implementing one class.

### TD-10 No fake AI answers
**Decision:** Without a key, `/ai/ask` returns 503 and explains how to configure one. There is no
canned or template fallback dressed up as AI. The guarded SQL workbench and SQL library remain
available.

### TD-11 FastAPI + server-side analytics; thin React client
**Decision:** Every figure is computed on the server from the warehouse; the client only formats
and visualises. Filters are URL-synced for shareable views.
**Consequences:** No hardcoded statistics; Power BI and the API return the same numbers.

### TD-12 Visual design
**Decision:** A validated categorical palette (CVD-checked), colour assigned by entity (not
rank), a single y-axis per chart, status colours always paired with an icon and label, and a
chart/table toggle.

### TD-13 Reports with fpdf2 + matplotlib
**Decision:** Pure-Python PDF generation, with no headless browser in the image.
**Consequences:** A small image and deterministic output, but simpler layouts than HTML-to-PDF.

### TD-14 Docker image runs the pipeline on first start
**Decision:** The entrypoint bootstraps and builds the warehouse when it is empty
(`--if-empty`), so `docker compose up` gives a working system.
**Consequences:** The first start takes a few minutes; `RUN_PIPELINE_ON_START=false` disables it.

### TD-15 Pinned dependencies
**Decision:** `requirements*.txt` pin the exact versions that were tested; `pyproject.toml` keeps
compatible ranges for library-style installs.

### TD-16 Synthetic history anchored to a reference date
**Context:** With a fixed 2022–2025 history, the "future" forecast was already in the past by late 2026.
**Decision:** `DATA_END_DATE` (default: the day the pipeline runs) and `DATA_HISTORY_YEARS` (4) set the
window. Injected events are month-day templates placed in the last complete event year, and dbt
receives the history start from the generation manifest. Tests and CI pin the date.
**Consequences:** Dashboards, comparisons and forecasts stay current. A rebuild on another day produces
different (still deterministic) data, so pin `DATA_END_DATE` when byte-identical rebuilds matter.

### TD-17 One AI request per question; the summary is computed, not generated
**Context:** The free tier of the AEIP AI Studio project allows a few hundred requests a day. The old flow
used two or three requests per question and asked the model to restate numbers.
**Decision:** The model only proposes SQL (with a short approach). The answer is a deterministic summary
of the returned rows. An AI-written interpretation is a separate request, made only when the user clicks
*Explain with AI*, and its numbers are checked by the grounding check.
**Consequences:** About half the requests or fewer, and no model-invented numbers in the default answer.
The default prose is plainer than an LLM narrative.

### TD-18 AI budget, cooldown and cache stored in PostgreSQL
**Decision:** Per-minute and per-day ceilings (10 / 400 by default, below the observed 15 RPM / 500 RPD)
are checked and reserved in one transaction under an advisory lock. A 429 stores `retry_after_at`
(from `retryDelay`/`Retry-After`; until midnight Pacific for daily quotas), and nothing is retried in a
loop. Answers are cached under a key that includes the warehouse build, and every dbt build clears the
cache.
**Consequences:** Limits hold across restarts and several API workers. The counters are AEIP's own:
Google offers no API for the remaining quota, so the UI says so explicitly.

### TD-19 Model `gemini-3.5-flash-lite`
**Decision:** The exact identifier was verified with `models.list` for the configured key (it supports
`generateContent` on `v1beta`). It has the highest observed free-tier daily allowance (500 RPD) among the
project's available models. Temperature is not overridden, following the Gemini 3 guidance.
**Consequences:** Model changes stay a configuration change (`GEMINI_MODEL`). Other models listed for the
project have 20 RPD or none, so they are not used as automatic fallbacks.

### TD-20 Three-state health; AI is not part of it
**Decision:** `/health` reports `ok` / `degraded` (database up but warehouse missing, empty or last run
failed) / `unavailable` (database unreachable), with machine-readable reasons. The UI polls it and
words its banner by reason. AI configuration is reported separately and never changes the status.
**Consequences:** A stopped database is no longer mistaken for an unbuilt warehouse. The endpoint
always answers 200 because it doubles as the container liveness probe.
