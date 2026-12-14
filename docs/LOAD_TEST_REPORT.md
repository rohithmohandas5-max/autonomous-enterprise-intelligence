# Load test report (v1.1)

**Date:** 2026-12-15 · **Tool:** Locust 2.43.1 (`loadtest/locustfile.py`) · **Status:** locally verified.
Raw Locust statistics: `loadtest/results/2026-12-15_*.csv`.

## Environment

| Item | Value |
|---|---|
| Machine | Windows 11 laptop, 16 logical cores. Load generator, API and database on the same host |
| API | One uvicorn process (one event loop and FastAPI's thread pool), `APP_ENV=development`, runtime DB role `aeip_app` |
| Database | PostgreSQL 16.6 (local), database `aeip_test`, a full-scale copy of the warehouse |
| Dataset | Synthetic: 339,172 sales lines, 215,015 orders, 29,793 customers (DB 371 MB) |
| Gemini | **Mocked** (`loadtest/mock_gemini.py`, 400 ms latency) through `GEMINI_BASE_URL=http://127.0.0.1:8099`. No real quota was used |
| Limits | Per-IP rate limits disabled for the instance under test (every simulated user shares one IP). Throttling was tested separately, below. AI budget raised for the test instance only |

Traffic mix per simulated user, after one sign-in:

- **Viewers (80%)**, 1–4 s think time: dashboard GETs (KPIs, time series, breakdowns, customers,
  cohorts, products, marketing, operations, forecasts, churn, anomalies, data quality), root-cause
  analysis, scenarios, health.
- **Analysts (20%)**, 2–6 s think time: SQL-library queries (SQL-heavy), the SQL workbench, AI
  questions (half repeated, served from the cache; half unique, one mocked provider call each), KPIs.

## Results

| Run | Users | Requests | Failures | Throughput | p50 | p95 | p99 | Max | API CPU avg/max¹ | API RSS max | Runtime DB connections max |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Baseline (before the fixes) | 20 | 727 | 0 | 6.1 req/s | 85 ms | 3,800 ms | 4,000 ms | 4,254 ms | 10% / 139% | 258 MB | 10 |
| After | 20 | 881 | 0 | 7.4 req/s | 17 ms | 270 ms | 610 ms | 2,459 ms | 9% / 114% | 195 MB | 9 |
| After | 50 | 2,140 | 0 | 18.0 req/s | 18 ms | 180 ms | 520 ms | 1,036 ms | 22% / 125% | 203 MB | 7 |
| After | 100 | 4,129 | 0 | 34.7 req/s | 26 ms | 210 ms | 530 ms | 1,127 ms | 44% / 155% | 207 MB | 10 (+5 read-only) |
| Gemini mock failing 30% of calls | 50 | 1,616 | 9 (AI only) | 18.2 req/s | 17 ms | 200 ms | 510 ms | 3,488 ms | 23% / 124% | 209 MB | 7 |

¹ Percent of one core, sampled every 2 s with psutil. Throughput is bound by the simulated think time,
not by the server: at 100 users the API process averaged under half a core.

Per endpoint at 100 users (after): KPIs p50 10 ms / p95 28 ms; root-cause analysis 10 / 24 ms; time series
120 / 190 ms; SQL-library queries 110 / 600 ms (p99 1.1 s); AI repeated question (cache) 14 / 32 ms;
AI unique question (mocked provider) 540 / 580 ms; sign-in (Argon2id) 270 / 340 ms.

## Bottlenecks found and fixed

| Bottleneck | Evidence | Fix | Effect |
|---|---|---|---|
| Root-cause analysis | 3.8 s per request. 15 sequential queries, six of them full scans of `fact_sales` for one breakdown each, plus a correlated sub-query per row for product names | One `GROUPING SETS` scan for all seven breakdowns and a join to `dim_product`. Output checked **identical** to the old code for 10 filter/comparison combinations | 2–3× faster cold: 3.0 s → 1.5 s unfiltered, 0.35 s → 0.12 s filtered |
| KPIs and RCA recomputed for every view | KPI endpoint 1.1 s (41 queries) on every dashboard load | In-process result cache keyed by **warehouse build** (latest successful pipeline run) and exact parameters. TTL `ANALYTICS_CACHE_TTL_S` (900 s), 256 entries | Repeat views ~10 ms. Results can never be older than the data |
| One HTTP client per AI request | New TLS connection to Gemini for each call | One pooled `httpx` client per process | Keep-alive to the provider |

**Caveat:** the simulated users share a small set of filter combinations, so the cache hit rate is
high. A first view of a new filter combination still costs the cold path: about 1.1 s for KPIs and
0.1–1.5 s for RCA, depending on the filters.

## Failure recovery (Gemini returning 503 for 30% of calls)

- Dashboard and cached traffic were unaffected: aggregate p95 200 ms, 38/38 repeated questions answered
  from the cache.
- 23 unique questions: 14 answered (some after jittered retries; the mock received 24 calls), 2 failed
  with 503 after the retries were exhausted, and 7 were refused during the short post-outage cooldown.
- That run showed the cooldown being reported as **429 "rate limited"**, which was misleading. It now
  answers **503 `ai_provider_cooling_down`**, with a test.

## Abuse and throttling (default limits)

On the normally configured API (300 requests per minute per IP, 10 logins per minute):

- A burst of 400 requests in 1.1 s gave 299 × 200 and 101 × **429** with `Retry-After: 59`. No 5xx.
- Repeated failed logins were refused with 429. Account lockout after 5 failures is also enforced in
  the database (integration tests).
- `/health` answered 200 throughout.

## Connection pooling

Peak runtime-role connections: 10 (= pool 5 + overflow 5); read-only role 5 (3 + 2). No pool timeouts
or errors. For Cloud Run, size the database's `max_connections` to `max_instances × 15 + pipeline + admin`
(see [DATABASE_RECOVERY.md](DATABASE_RECOVERY.md)).

## Not covered

- Cloud Run and Cloud SQL latency. Nothing is deployed yet; the network adds latency, and a cold start
  adds a few seconds to the first request after idle.
- Multi-instance behaviour (each instance has its own rate-limit window and result cache).
- Real Gemini latency or quota. It was deliberately not load-tested.
