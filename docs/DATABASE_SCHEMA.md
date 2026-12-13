# Database schema

PostgreSQL 16. Column-level detail is in the generated [DATA_DICTIONARY.md](DATA_DICTIONARY.md).

## Schemas and ownership

| Schema | Built by | Purpose | Read-only role |
|---|---|---|---|
| `raw` | Alembic (`sql/migrations`) + pipeline loader | Cleaned, validated source data with lineage columns (`_ingestion_run_id`, `_loaded_at`) | none |
| `staging` | dbt (views) | Renaming, typing and light derivations, one model per source | none |
| `intermediate` | dbt (views) | Reusable joins: order lines with prices, order totals, customer order history | none |
| `analytics` | dbt (tables) | **Star schema and marts**: the reporting, BI and AI analyst layer | SELECT |
| `ml` | Alembic | Model registry and model outputs | SELECT |
| `ops` | Alembic | Pipeline runs, dataset loads, quarantine, DQ results, KPI snapshots, AI audit log, AI usage and answer cache, report runs | none |

## Star schema (`analytics`)

```
                       dim_date ───────────────┬───────────────┬──────────────┬──────────────┐
                          │                    │               │              │              │
 dim_geography ──┐        │                    │               │              │              │
 dim_channel ────┼── fact_orders ── fact_payments          fact_returns   fact_marketing_  fact_inventory_
 dim_customer ───┤        │                                    │          spend             snapshots
                 └── fact_sales (order line) ──────────────────┘              │                  │
 dim_product ────────────┘   │                                           dim_campaign       dim_product
 dim_supplier ── dim_product │                                               │
 dim_product_price_history   │                                     dim_marketing_channel
                             └── fact_customer_activity (customer × month)
```

### Facts

| Table | Grain | Keys | Measures |
|---|---|---|---|
| `fact_sales` | Order line | PK `order_item_id`; FK date, customer, product, geography, channel, order | quantity, gross/net sales, discount, COGS, gross profit, returned quantity, refund, net revenue |
| `fact_orders` | Order | PK `order_id`; FK date, customer, geography, channel | order totals, discount, shipping, fulfilment dates, days to ship and deliver, on-time flag, customer order number |
| `fact_payments` | Payment attempt | PK `payment_id`; FK order, date | amount, method, status |
| `fact_returns` | Returned order line | PK `return_id`; FK order line, product, customer, date | quantity returned, refund, reason |
| `fact_marketing_spend` | Campaign × day | FK campaign, date | spend, impressions, clicks, CTR, CPC |
| `fact_inventory_snapshots` | Product × week | FK product, date | opening, received, demanded, closing, back-ordered units; on order; value; stock-out flag |
| `fact_customer_activity` | Customer × active month | FK customer | orders, net sales and items in the month |

### Dimensions

| Table | Grain | Notes |
|---|---|---|
| `dim_date` | Day (history start to one year after the last order) | `date_key` YYYYMMDD; calendar attributes; retail events; holiday names and counts from the real holiday calendar |
| `dim_customer` | Customer | Sign-up and acquisition attributes; lifetime metrics and lifecycle status as of the data's last date; `is_legacy` for customers who pre-date the history |
| `dim_product` | Product | Category, brand, supplier, current price and cost, launch date |
| `dim_product_price_history` | Product × validity interval | Type 2-style price and cost history used to cost order lines at order time |
| `dim_geography` | Country | Region, currency, standard delivery days |
| `dim_channel` | Sales channel | Web, app, marketplace, retail |
| `dim_campaign` | Campaign | Marketing channel, target region, budget, dates |
| `dim_marketing_channel` | Marketing channel | Group and paid flag (dbt seed) |
| `dim_supplier` | Supplier | Lead time and reliability |

### Marts

`mart_monthly_kpis`, `mart_region_monthly`, `mart_channel_monthly`, `mart_product_performance`,
`mart_customer_rfm`, `mart_cohort_retention`, `mart_marketing_channel_monthly`,
`mart_campaign_performance` and `mart_inventory_health`. These are pre-aggregated for dashboards
and BI.

### Integrity

- Primary and foreign keys are **real PostgreSQL constraints**, added by dbt post-hooks
  (`dbt/macros/constraints.sql`); there are 31 foreign keys. A broken relationship fails the
  build.
- 104 dbt tests: unique and not-null keys, accepted values, relationships, and 8 custom
  reconciliation tests (`dbt/tests/`). These check that `fact_sales` reconciles to `raw`, that
  order totals equal the sum of their lines, that payments cover orders, that returns stay
  within purchased quantity, that marketing spend reconciles, that monthly KPIs match the
  facts, that cohort month 0 is complete, and that no orders are dated after the as-of date.
- Indexes on date and foreign-key columns serve the dashboard filters.

## `ml` schema

| Table | Purpose |
|---|---|
| `model_runs` | One row per candidate model per refresh: family, name, data cutoff, parameters (including `refresh_id` and scope), metrics, evaluation detail, `is_selected`, artifact path |
| `forecast_points` | Backtest and forecast points with 80% and 95% intervals, keyed by model run |
| `churn_scores` | Customer churn probability, risk tier and descriptive signals at the scoring date |
| `anomalies` | Series, grain, dimension, period, observed vs expected, bounds, score, severity, evidence and hypotheses (JSONB) |

## `ops` schema

| Table | Purpose |
|---|---|
| `pipeline_runs` | Run ID, trigger, status, per-step log (JSONB), summary, error |
| `dataset_loads` | Per dataset per run: rows read, duplicates removed, quarantined, loaded, values standardised, nulls, checksum, schema hash, schema drift flag |
| `quarantine_records` | Up to 500 rejected rows per rule per run, with rule and reason |
| `data_quality_results` | Check ID, dimension, dataset, status, severity, observed vs threshold; includes dbt test results |
| `kpi_snapshots` | KPI values captured on each run |
| `ai_query_log` | Questions and workbench queries: validated SQL, status, rejection code, rows, latency |
| `ai_usage` | One row per AI request outcome: provider calls with provider-reported tokens (prompt, output, thinking), status, HTTP status, latency and any cooldown (`retry_after_at`); cache hits and requests blocked by AEIP's limits. Basis of `GET /ai/usage` and of the budget checks |
| `ai_response_cache` | Cached analyst answers keyed by a SHA-256 of question, filters, model, prompt version and warehouse build; expiry, hit count. Cleared on every dbt build |
| `report_runs` | Generated reports and their file paths |

## Migrations

```bash
python scripts/run_pipeline.py --bootstrap-only   # alembic upgrade head + roles/grants (idempotent)
```

- `20261213_0001`: the `raw`, `ops` and `ml` schemas.
- `20261213_0002`: widens `ml.anomalies.method` to text.
- `20261214_0003`: `ops.ai_usage` and `ops.ai_response_cache`.
