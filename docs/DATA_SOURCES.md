# Data sources

## Classification

| Data | Origin | Real or synthetic |
|---|---|---|
| Customers, orders, order items, payments, returns, products, prices, suppliers, campaigns, marketing spend, inventory | `data_pipeline/generation/synthetic.py` | **Synthetic**: a fictional company with fictional names |
| Countries, regions, sales channels | `data_pipeline/generation/reference.py` | Real country codes; fictional business attributes such as delivery days |
| Public holidays (16 countries, every year of the history; seed file covers 2023–2026) | Nager.Date API (`https://date.nager.at`), cached to `data/seeds/public_holidays.csv` | **Real** public-holiday calendar |

The API (`GET /api/v1/dataset`) and every UI page show a **SYNTHETIC DATA** classification.
No figure in this repository describes a real company.

## Why synthetic data

The platform needs data that (1) covers every domain at once (sales, customers, marketing,
inventory, fulfilment and returns for the same business), (2) can be redistributed with the
repository, (3) has **known ground truth** so anomaly detection and root-cause analysis can be
validated, and (4) is reproducible. No public dataset meets all four (see the survey below).

## Generator design

- **Deterministic:** one seed (`DATA_SEED`, default 42) and scale (`DATA_SCALE`) produce
  identical files. `tests/test_generation.py` asserts this.
- **Causal, not random noise:** marketing spend drives acquisition with diminishing returns.
  Customers have latent engagement and lifetimes, so churn is an observable process.
  Seasonality is category-specific, with Black Friday and year-end peaks and holiday effects
  from the real calendar. Delivery times depend on geography; inventory is replenished with
  supplier lead times; returns depend on category and delivery lateness.
- **Timeline.** The history ends at a reference date and covers `DATA_HISTORY_YEARS` (default 4)
  calendar years, the last one partial: `DATA_END_DATE=2026-12-14` gives 2023-01-01 → 2026-12-14.
  If `DATA_END_DATE` is empty, the pipeline uses the day it runs, so dashboards and forecasts stay
  current. Tests and CI pin the date for reproducibility. The same seed, scale and reference date
  always produce identical files.
- **Scale 1.0** (2023-01-01 → 2026-12-14) produces about 29.8k customers (5k pre-existing),
  about 218k orders and 344k order lines, plus 138 products, 18 suppliers, 108 campaigns, 16 countries
  in 4 regions and 4 sales channels. Exact counts are in `data/generated/generation_manifest.json` and in
  the pipeline run summary.
- **Injected business events** (ground truth for anomaly detection and RCA). They are defined as
  month-day windows in `SCENARIO_EVENT_TEMPLATES` and placed in the **event year**: the last
  history year if the history reaches December, otherwise the year before. All windows therefore lie
  inside the history. The dated list is in the generation manifest and in `GET /api/v1/dataset`
  (`scenario_events`). For the 2026-12-14 reference date, the event year is 2026:

  | ID | Window (event year) | Effect |
  |---|---|---|
  | `EU_ELECTRONICS_DISRUPTION` | 03-10 → 04-13 | About 70% of Europe Electronics order lines lost |
  | `HEADPHONES_DEFECT_RETURNS` | 06-10 → 08-20 | Return probability of one SKU rises to about 32% |
  | `SITE_OUTAGE` | 09-16 | Orders fall to about 30% of normal for one day |
  | `NA_PAID_SOCIAL_EFFICIENCY_DROP` | 07-01 → 09-30 | North America Paid Social acquisition efficiency halves |
  | `APAC_CARRIER_DELAYS` | 11-03 → 11-23 | Asia Pacific transit times +4 days |
  | `SUPPLIER_LEAD_TIME_SHOCK` | 03-01 → 05-31 | Lead time of supplier SUP001 doubles |

- **Injected data-quality defects** (counted in the manifest's `injected_quality_issues`, so the
  cleaning layer is tested against exact numbers): exact duplicate orders, invalid order
  timestamps (which orphan their lines, payments and returns), negative quantities, missing unit
  prices, returns dated before their order, country-name variants instead of ISO codes, and
  missing customer segments. In the latest full run (2026-12-14), ingestion removed 860 duplicate orders,
  quarantined 64 orders, 297 order lines, 66 payments and 18 returns, and
  loaded the rest (886,282 rows in total). See the Data Quality page.

## Public datasets considered

These were evaluated as alternatives or supplements. The licence notes reflect each source's
published terms as generally understood; **re-check the current terms before any use.**

| Dataset | Content | Why not used as the primary source |
|---|---|---|
| Olist Brazilian E-Commerce (Kaggle) | About 100k orders 2016–2018 with items, payments, reviews, sellers and geolocation | No marketing spend or inventory; one country; licence commonly listed as CC BY-NC-SA 4.0 (non-commercial, share-alike) |
| UCI Online Retail / Online Retail II | UK online retailer transactions 2009–2011 | No costs, marketing, inventory or fulfilment; heavily wholesale |
| Instacart Market Basket Analysis | 3M grocery orders without dates or prices | No monetary values; competition terms restrict use |
| Rossmann Store Sales / M5 (Walmart) | Store- or item-level daily sales with promotions and calendars | Excellent for forecasting, but no customers, churn or marketing; competition rules restrict redistribution |
| IBM Telco Customer Churn (sample) | About 7k subscription customers with a churn flag | A static snapshot with no transactions; a different business model |
| Nager.Date public holidays | Public holidays for 100+ countries | **Used**, for real holiday calendars (open project; MIT-licensed code) |

**Recommendation for real deployments.** The ingestion layer is source-agnostic. Each dataset
is defined by a spec in `data_pipeline/specs.py` (columns, types, keys, rules). To point the
platform at real extracts, write files matching the specs, or add a connector in
`data_pipeline/ingestion/connectors.py`, then run `--steps ingest dbt_build ml_refresh
kpi_snapshot`. Remove the synthetic classification only when the data is real.

## Holiday data handling

`USE_HOLIDAY_API=true` fetches the holidays for each country and year from Nager.Date with a
timeout and a generic User-Agent. Any failure falls back to the committed seed file, so the
pipeline works offline and in CI (`USE_HOLIDAY_API=false`). Holidays are validated (ISO country
code, date range, de-duplication) like any other source; the latest run removed 2 duplicates and
quarantined 8 rows.
