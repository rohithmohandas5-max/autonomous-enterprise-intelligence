# Power BI guide

**Status:** the assets are validated against the warehouse. **No `.pbix` exists in this repository**,
and none will be added unless it is built in Power BI Desktop.

A `.pbix` is a Power BI Desktop file. It is created by Desktop when you load data and build visuals,
and cannot honestly be produced any other way. Power BI Desktop is not installed on the development
machine, so this step is the owner's (about 30–45 minutes).

## What is ready

| Asset | Checked |
|---|---|
| `powerbi/power_query/*.m`: 17 queries (14 warehouse tables, forecast, churn scores, anomalies) | Every table exists; the native SQL in the prediction queries runs; every typed column exists (223 columns) |
| `powerbi/measures.dax`: 41 measures mirroring the KPI engine | Every `Query[column]` reference (31) exists; every `[Measure]` reference is defined |
| `powerbi/theme.json` | The platform's colour-blind-safe palette |
| `scripts/export_powerbi.py` | CSV export through the read-only role, for use without a database connection |

Run the check yourself at any time. It is also part of CI:

```bash
python scripts/validate_powerbi.py      # POWER BI VALIDATION PASSED
```

## Build the report (owner)

1. **Install** Power BI Desktop from the Microsoft Store (publisher *Microsoft Corporation*) or from
   <https://www.microsoft.com/power-platform/products/power-bi/desktop>.
2. **Parameters:** Home → Transform data → Manage parameters → New. Create two text parameters:
   - `PgServer` = `localhost:5432`
   - `PgDatabase` = `aeip`
3. **Queries:** for each file in `powerbi/power_query/` except `_Parameters.m` and `FactSales_FromCsv.m`:
   1. New source → Blank query.
   2. Open the Advanced editor and paste the file.
   3. Name the query exactly as the file (for example `FactSales`).
4. **Credentials:** when asked, choose **Database**, user `aeip_readonly`, and the password
   `READONLY_DB_PASSWORD` from `.env`. Encryption: the local server accepts unencrypted connections on
   localhost only. Never use the owner account in a report.
5. **Model:**
   - Mark `DimDate` as the date table on `full_date`.
   - Create relationships from the fact tables to the dimensions (single direction, many-to-one):
     - `date_key` → `DimDate[date_key]`
     - `customer_id` → `DimCustomer`
     - `product_id` → `DimProduct`
     - `channel_code` → `DimChannel`
     - `country_code` → `DimGeography`
     - `campaign_id` → `DimCampaign` (marketing spend)
     - `DimProduct[supplier_id]` → `DimSupplier`
6. **Measures:** create a table `_Measures` (Enter data, one empty column). Add each measure from
   `measures.dax`, one per *New measure*.
7. **Theme:** View → Themes → Browse for themes → `powerbi/theme.json`.
8. **Pages** (suggested, mirroring the web app):
   - Overview: KPI cards and Net Sales by month with PY
   - Sales: by region, category and channel
   - Customers: cohort retention
   - Forecast: actual vs predicted with 80%/95% bands, titled **"Forecast (model predictions)"**
   - Churn: risk bands, titled **"Predicted churn risk"**
   - Operations
9. **Labels:** add a visible text box on every page: *"Synthetic data, generated for demonstration. No
   figure describes a real company."*
10. **Save** as `powerbi/AEIP.pbix` and check the totals:
    - Net Sales (all dates) must equal the web app's total for the same filters, about **55.52 M** in the
      current build. `scripts/model_report.py` and `GET /api/v1/kpis` give the reference values.
    - Orders: **215,015**.

## Committing the `.pbix`

A `.pbix` embeds imported data. Before committing:
- Keep the data synthetic (it is).
- Make sure no credentials are stored. Power BI keeps credentials in the user profile, not in the file.
- Keep it under GitHub's 100 MB file limit.

At full scale the file is expected to be about 20–40 MB. If it is larger, publish a `.pbit` template
instead (File → Export → Power BI template), which contains no data.

Without Power BI Desktop, the same analyses are available in the web app, and as CSV through
`scripts/export_powerbi.py`.
