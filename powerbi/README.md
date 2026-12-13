# Power BI assets

Use these assets to rebuild the platform's dashboards in Power BI Desktop on top of the same
warehouse. The DAX measures mirror the API's KPI engine (`backend/app/analytics/kpi_engine.py`)
and `docs/KPI_DEFINITIONS.md`, so the numbers match.

> **Data notice:** the business data is **synthetic**. Visuals built on `ml.*` tables show
> **predictions** and should be labelled as model output.

This folder does **not** contain a `.pbix` file. A `.pbix` can only be authored in Power BI
Desktop (Windows), which was not used to build the project. Everything needed to create one in
about 15 minutes is here:

| File | Purpose |
|---|---|
| `power_query/_Parameters.m` | `PgServer` / `PgDatabase` parameters and the PostgreSQL source |
| `power_query/*.m` | One query per warehouse table, plus `Forecast`, `ChurnScores` and `Anomalies` (selected model runs only) |
| `power_query/FactSales_FromCsv.m` | Template for loading the CSV export instead of a live connection |
| `measures.dax` | Financial, time-intelligence, customer, operations, marketing and prediction measures |
| `theme.json` | Report theme using the platform's validated colour palette |
| `exports/` | Output folder for `python scripts/export_powerbi.py` (git-ignored) |

## Option A: live connection (recommended)

1. Start the stack (`docker compose up -d`) or a local PostgreSQL with the pipeline already run.
2. In Power BI Desktop, go to **Home → Transform data → Manage parameters** and create the
   text parameters `PgServer` (for example `localhost:5433` for Docker, or `localhost:5432`) and
   `PgDatabase` (`aeip`).
3. For each file in `power_query/`, create a **Blank query**, open the **Advanced editor**, paste
   the file's contents, and name the query after the file.
4. When prompted for credentials, choose **Database** and use the **read-only** role
   (`READONLY_DB_USER` / `READONLY_DB_PASSWORD` from `.env`). It can only read `analytics` and `ml`.
5. Import mode is fine: the largest table, `fact_sales`, has about 344k rows at scale 1.0.

## Option B: CSV files

```bash
python scripts/export_powerbi.py          # writes powerbi/exports/*.csv through the read-only role
```

Create an `ExportFolder` text parameter that holds the absolute path to `powerbi/exports`.
`FactSales_FromCsv.m` shows the pattern, including column types; repeat it for the other files.

## Model relationships

Mark `DimDate` as the date table (on `full_date`), then create these relationships:

| From (many) | To (one) | Notes |
|---|---|---|
| `FactSales[order_date]` | `DimDate[full_date]` | active |
| `FactOrders[order_date]` | `DimDate[full_date]` | active |
| `FactReturns[return_date]` | `DimDate[full_date]` | active |
| `FactMarketingSpend[spend_date]` | `DimDate[full_date]` | active |
| `FactInventory[snapshot_date]` | `DimDate[full_date]` | active |
| `DimCustomer[signup_date]` | `DimDate[full_date]` | **inactive**; used by `New Customers (Acquired)` via `USERELATIONSHIP` |
| `FactSales[customer_id]` | `DimCustomer[customer_id]` | active |
| `FactSales[product_id]` | `DimProduct[product_id]` | active |
| `FactSales[country_code]` | `DimGeography[country_code]` | active |
| `FactSales[channel_code]` | `DimChannel[channel_code]` | active |
| `FactInventory[product_id]` | `DimProduct[product_id]` | active |
| `FactMarketingSpend[campaign_id]` | `DimCampaign[campaign_id]` | active |
| `DimProduct[supplier_id]` | `DimSupplier[supplier_id]` | active |
| `ChurnScores[customer_id]` | `DimCustomer[customer_id]` | active |

Set every relationship to single-direction filtering, from dimension to fact.

## Suggested report pages

1. **Executive**: cards for Net Sales, Gross Margin %, Orders, AOV, Active Customers and
   Net Sales YoY %; a line chart of Net Sales by month; bars by region and category.
2. **Customers**: a cohort matrix from `MartCohortRetention` (rows `cohort_month`, columns
   `months_since_first_order`, values `retention_rate`) and lifecycle status counts.
3. **Marketing**: Spend, Paid New Customers and CAC by `DimCampaign[marketing_channel]`.
4. **Operations**: On-time Delivery Rate % by region and month, and Stock-out Rate % by category.
5. **Predictions**: `Forecast` (actual vs predicted with an 80% band) and the `ChurnScores` risk
   tiers. Title these visuals "Prediction".

## Validation

After building the model, compare a few figures with the API for the same period, for example
`GET /api/v1/kpis?start_date=2025-01-01&end_date=2025-12-31` (any full year inside the history). Net Sales, Orders, AOV and
Gross Margin should match exactly. Ratios computed over different grains, such as retention,
follow the definitions in `docs/KPI_DEFINITIONS.md`.
