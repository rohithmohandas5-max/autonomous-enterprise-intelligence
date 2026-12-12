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
