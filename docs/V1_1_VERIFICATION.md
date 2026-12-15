# v1.1 verification, 15 December 2026

Baseline 5868ae3. All results below are for the local hosting/free-tier working tree and disposable PostgreSQL 16.6 databases. No live Gemini requests, hosted publication, paid resources or release tag were used.

## Local results

| Check | Result |
| --- | --- |
| Ruff, TypeScript and Vite production build | Passed |
| pytest | 248 passed, 0 failed, 0 skipped. 120 non-integration and 128 integration. One Starlette TestClient deprecation warning |
| Vitest | 28 passed, 0 failed, 0 skipped |
| Playwright, Chrome | 22 passed, 0 failed, 0 skipped |
| dbt | Rebuilt stg_orders. 103 passed, 1 warning, 0 errors, 0 skipped. 127 discrepancies in assert_payments_cover_orders remain visible |
| pip-audit and npm audit --omit=dev | No known vulnerabilities reported |
| Local HTTPS production-mode smoke | 67/67 including all reports and all 47 SQL analyses. Session and database report survived restart. Measured Windows RSS 110 MiB at start, 265 MiB peak, 201 MiB at end with a single hash slot |
| Power BI structural checks | 17 warehouse queries, 223 columns, 42 measure definitions, 35 column references. Independent SQL expectations in backend/tests/test_financial_contract.py. DAX engine and PBIX unverified |

An earlier run was interrupted when a PostgreSQL test query stalled. The isolated cluster recovered and the final run used a bounded sleep for the statement timeout test. The original local PostgreSQL cluster was left shut down.

## Recovery and publication

The latest supplied archive was revision 0004. Restored size was 397,914,595 bytes. Both the 0004 upgrade and empty database bootstrap reached 0005. A new archive restored with 58/58 table counts matching the upgraded copy. Removing a schema entry from a disposable restore list produced an error and zero committed project schemas.

The isolated publication candidate measured 246,256,099 bytes. Publication refused a populated destination. The source and candidate agreed on 210,217 revenue orders, 4,798 cancelled orders, 29,793 customers, overall forecast 4,538,185.33, 13,210 selected churn scores and 75 selected anomalies. No hosted credentials or live provider checks were involved.

Eligible sales are completed, shipped and processing orders. Unknown, cancelled and null statuses are ineligible. Refunds are separate amounts on eligible order lines. Sales were USD 54,259,118.46, refunds USD 2,569,359.28 and net revenue USD 51,689,759.18. The old unfiltered checksum included USD 1,262,530.35 across 7,563 cancelled lines.

## Open evidence

Docker was unavailable locally. The CI workflow contains a production container check with a 512 MiB limit. Confirm the actual branch run before relying on it. Render CPU, cold starts, Neon TLS, pooled sessions, quotas and actual Desktop visuals remain unverified. Follow [the free-hosting runbook](FREE_HOSTING.md). Do not publish a release tag based on these local results.
