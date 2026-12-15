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
| `powerbi/measures.dax`: 42 definitions for Desktop validation | Every `Query[column]` reference (35) exists; every `[Measure]` reference is defined |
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
   - Add the inactive relationship from DimCustomer[signup_date] to DimDate[full_date] for acquisition measures.
   - Connect Forecast[forecast_date] to DimDate[full_date] with calendar coverage through the forecast horizon. Map FactInventory[snapshot_date] and FactMarketingSpend[spend_date] through the date dimension once each. Avoid duplicate active paths.
   - Overall forecasts use only metric net_sales. Regional series require separate filtered visuals. Do not combine them with the overall series.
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
    - Net Sales (all dates) must equal the web app's total for the same filters, **USD 54,259,118.46** for the 2026-12-15 06:37 backup. `scripts/model_report.py` and `GET /api/v1/kpis` give the reference values.
    - Revenue orders: **210,217**. Exclude 4,798 cancelled orders. Refunds are USD 2,569,359.28. Net revenue is USD 51,689,759.18.
    - Overall forecast sum for that snapshot is 4,538,185.33. Compare repeat buyers with two distinct eligible orders in the period and inventory value with the average of weekly totals.
    - Run the financial-contract tests for independent SQL expectations. Verify results in Desktop for all dates and filtered periods before accepting the PBIX. The structural validator cannot execute DAX.

## Committing the `.pbix`

A `.pbix` embeds imported data. Before committing:
- Keep the data synthetic (it is).
- Make sure no credentials are stored. Power BI keeps credentials in the user profile, not in the file.
- Keep it under GitHub's 100 MB file limit.

At full scale the file is expected to be about 20–40 MB. If it is larger, publish a `.pbit` template
instead (File → Export → Power BI template), which contains no data.

Without Power BI Desktop, the same analyses are available in the web app, and as CSV through
`scripts/export_powerbi.py`.
