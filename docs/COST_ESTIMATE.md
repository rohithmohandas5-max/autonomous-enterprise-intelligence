# Cost estimate: Google Cloud, asia-south1 (Mumbai)

**Status:** estimate only. **Nothing has been created and no billing has been enabled.**
Prepared 2026-12-15. Prices change; confirm in the [Google Cloud pricing calculator](https://cloud.google.com/products/calculator)
with region `asia-south1` before approving.

## Assumptions

| Assumption | Value |
|---|---|
| Exchange rate | **₹93 = US$1** (early-December 2026 market range ₹92.2–93.0). Google bills Indian accounts in INR at its own rate |
| GST | Indian billing accounts are charged **18% GST** on top; shown separately |
| Month | 730 hours |
| Usage | A portfolio/demo workload: a few users, up to a few thousand requests a day, nightly or on-demand pipeline runs |
| Database | 371 MB today. 10 GB SSD provisioned (the minimum sensible size), 7 daily backups plus 7 days of point-in-time recovery |
| Free tiers | Cloud Run, Secret Manager, Logging and Monitoring free allotments apply per billing account or project and are included. A new Google Cloud account may also have trial credits; **not assumed** |

## Price sources

| Item | Price used | Source |
|---|---|---|
| Cloud SQL db-g1-small (shared core) | **$0.042/h in Mumbai** ($0.035 in Iowa) | Mumbai: Cloud Billing Catalog figures published by [Usage.ai](https://instances.usage.ai/gcp/sql/db-g1-small) and [Bytebase](https://www.bytebase.com/dbcost/cloudsql-pricing/) (both ≈ $0.042/h). Iowa: [Cloud SQL pricing](https://cloud.google.com/sql/pricing) |
| Cloud SQL dedicated core (Enterprise) | Iowa $0.0413/vCPU-h and $0.007/GiB-h; HA $0.0826 and $0.014. **Mumbai estimated at 1.2× Iowa** (the db-g1-small ratio) | [Cloud SQL pricing](https://cloud.google.com/sql/pricing) |
| Cloud SQL SSD storage and backups | Iowa $0.17 and $0.08 per GB-month; Mumbai estimated at 1.2× | [Cloud SQL pricing](https://cloud.google.com/sql/pricing) |
| Cloud Run | asia-south1 is a **Tier 1** region. Active: $0.000024/vCPU-s, $0.0000025/GiB-s, $0.40 per million requests. Idle minimum instance: $0.0000025/vCPU-s and $0.0000025/GiB-s. Free each month: 180,000 vCPU-s, 360,000 GiB-s, 2 M requests | [Cloud Run pricing](https://cloud.google.com/run/pricing) |
| Secret Manager | 6 active versions and 10,000 accesses a month free; then $0.06/version-month and $0.03 per 10,000 | [Secret Manager pricing](https://cloud.google.com/secret-manager/pricing) |
| Logging and Monitoring | Logs: 50 GiB/project/month free, then $0.50/GiB; 30-day retention free. Uptime checks: 1 M executions/project free. Alerting charges do not start before 1 Sept 2027 | [Observability pricing](https://cloud.google.com/stackdriver/pricing) |
| Artifact Registry | About $0.10/GB-month beyond a 0.5 GB free allowance (**not confirmed**: the official page did not load during research) | [Artifact Registry pricing](https://cloud.google.com/artifact-registry/pricing) |

**Cloud SQL Mumbai rates other than db-g1-small are derived, not quoted.** They are the main
uncertainty in the resilient total, probably within ±10%.

## Configuration 1: lowest cost (recommended to start)

Cloud SQL **db-g1-small** (shared vCPU, 1.7 GB RAM, single zone), Cloud Run **min 0 / max 3** instances (1 vCPU, 1 GiB).

| Item | Calculation | US$/month | ₹/month |
|---|---|---:|---:|
| Cloud SQL instance | 730 h × $0.042 | 30.66 | 2,851 |
| Cloud SQL SSD | 10 GB × $0.204 | 2.04 | 190 |
| Cloud SQL backups and PITR logs | ≈ 3 GB × $0.096 | 0.29 | 27 |
| Cloud Run API | scales to zero; light use stays inside the free tier | 0.00 | 0 |
| Cloud Run pipeline job | ≈ 30 runs × 10 min × 2 vCPU / 4 GiB: about 36,000 vCPU-s, inside the free tier | 0.00 | 0 |
| Artifact Registry | ≈ 3 GB (5 images kept, shared layers) | 0.25 | 23 |
| Secret Manager, Logging, Monitoring | inside free allotments | 0.00 | 0 |
| Network egress | < 5 GB | 0.60 | 56 |
| **Subtotal** | | **33.84** | **≈ 3,147** |
| GST 18% | | 6.09 | 566 |
| **Total** | | **≈ 39.9** | **≈ ₹3,700 / month** |

Trade-offs:
- Shared-core instances are **not covered by the Cloud SQL SLA**.
- Maintenance or a zone outage stops the database. Backups and PITR still protect the data.
- The first request after an idle period waits for a cold start of a few seconds.

## Configuration 2: resilient

Cloud SQL **db-custom-1-3840** (1 dedicated vCPU, 3.75 GB RAM) with **regional high availability**
(standby in a second zone, automatic failover, SLA). Cloud Run **min 1 / max 5** (no cold starts).

| Item | Calculation | US$/month | ₹/month |
|---|---|---:|---:|
| Cloud SQL HA vCPU | 730 h × $0.0826 × 1.2 | 72.36 | 6,729 |
| Cloud SQL HA memory | 730 h × 3.75 GiB × $0.014 × 1.2 | 45.99 | 4,277 |
| Cloud SQL SSD (HA, both zones) | 10 GB × $0.204 × 2 | 4.08 | 379 |
| Cloud SQL backups and PITR logs | ≈ 5 GB × $0.096 | 0.48 | 45 |
| Cloud Run minimum instance (idle) | 2,628,000 s × (1 vCPU × $0.0000025 + 1 GiB × $0.0000025) | 13.14 | 1,222 |
| Cloud Run active use and pipeline job | mostly inside the free tier | 1.00 | 93 |
| Artifact Registry, Secret Manager, observability | as above | 0.25 | 23 |
| Network egress | < 10 GB | 1.20 | 112 |
| **Subtotal** | | **138.5** | **≈ 12,880** |
| GST 18% | | 24.93 | 2,318 |
| **Total** | | **≈ 163.4** | **≈ ₹15,200 / month** |

## What changes the bill

| Change | Effect |
|---|---|
| Stopping the Cloud SQL instance (activation policy NEVER) when not demonstrating | The instance charge stops; storage, backups and the reserved IP are still billed |
| Higher traffic | Cloud Run grows roughly linearly after the free tier. The load test served 100 users from one instance at under half a CPU core |
| Deleting the project | Stops all charges (after the data is exported) |
| Gemini | **Not billed through this project.** The API key belongs to Google AI Studio; its own quota and billing apply. AEIP enforces a daily request and token budget |

## Budget alerts

The provisioning plan adds a **budget of ₹4,500/month** (lowest) or **₹17,500/month** (resilient),
with e-mail alerts at 50%, 90% and 100% of actual spend and 100% of forecast spend.

**A budget alert does not stop spending.** It sends a notification only. A hard cap would need a
budget → Pub/Sub → function that disables billing, which also shuts the service down. That is not
configured unless you ask for it.

## Approval required

Before anything is created, you need to approve:

1. The Google Cloud **project ID** to use (an existing project with billing linked, or one you create).
2. **One configuration**: lowest (≈ ₹3,700/month incl. GST) or resilient (≈ ₹15,200/month incl. GST).
3. The **budget amount** and alert e-mail address.
4. Storing the Gemini API key in Secret Manager (optional; without it the AI analyst reports "not configured").
