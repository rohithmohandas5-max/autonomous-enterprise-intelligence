# Analytics methodology

All business data is **synthetic** (see [DATA_SOURCES.md](DATA_SOURCES.md)). The methods below
are what a production deployment would use; the figures quoted come from the latest full-scale
run (`DATA_SCALE=1.0`, seed 42) and are reproduced by `python scripts/run_pipeline.py`.

## 1. KPIs

31 KPIs in five domains (financial, customer, operations, marketing, product), each with a formula,
business meaning, required fields, aggregation, missing-data rule and limitations. See
[KPI_DEFINITIONS.md](KPI_DEFINITIONS.md), which is generated from the code. Principles:

- Ratios are **ratios of sums** over the same period, never averages of ratios.
- Comparisons use the previous equal-length period and the same dates one year earlier. Rates
  report percentage-point change.
- A KPI that cannot honour an active filter (for example, marketing spend has no product
  category) returns no value with an explanation. It never silently ignores the filter.
- The trailing partial month or week is flagged (`partial_last_period`) so a short period is
  not mistaken for a decline.

## 2. Forecasting (daily net sales)

**Candidates** (`backend/app/ml/forecasting.py`):

| Model | Type |
|---|---|
| `seasonal_naive_7` | Baseline: the same weekday of the last observed week |
| `seasonal_naive_364` | Baseline: the same weekday 52 weeks earlier × trailing year-over-year growth |
| `holt_winters` | Damped additive trend, multiplicative weekly seasonality |
| `calendar_regression` | OLS on log sales: trend hinges, weekday, yearly Fourier terms, retail events (Black Friday weekend, year-end), public-holiday share. Intervals come from the OLS predictive distribution. |

**Evaluation.** Expanding-window, rolling-origin backtest: 3 folds × a 90-day horizon. Training
data always precedes test data; there is **no random split** (`backend/tests/test_forecasting.py`
asserts this ordering). The metrics are MAE, RMSE, MAPE, error in the horizon total, and the
empirical coverage of the 80% and 95% intervals.

**Selection.** The lowest mean MAPE wins; the winner is refitted on all data to forecast 90 days.
This runs independently for the whole company and for each region.

**Latest results** (build of 2026-12-14, history 2023-01-01 → 2026-12-14; reproduce with
`python scripts/model_report.py`). Whole company:

| Model | Mean MAPE | 80% coverage | 95% coverage |
|---|---|---|---|
| **calendar_regression (selected)** | **0.109** | 0.82 | 0.97 |
| seasonal_naive_364 (baseline) | 0.152 | n/a | n/a |
| holt_winters | 0.168 | 0.56 | 0.69 |
| seasonal_naive_7 (baseline) | 0.211 | n/a | n/a |

Calendar regression beats the best baseline by about 28% in MAPE, and its intervals are close to
nominal coverage; Holt-Winters intervals are under-covered. The 90-day forecast runs from
2026-12-15 to 2027-03-14 (the day after the last observed date onwards). Region-level series are
noisier: calendar regression was selected for Europe (MAPE 0.219) and North America (0.196), and
Holt-Winters narrowly won Asia Pacific (0.264 vs 0.267) and Latin America (0.319 vs 0.361). The
dashboard shows every candidate's metrics so a reader can see that differences of this size are small.
The previous build (2022–2025 history) gave 0.119 vs 0.168; the figures differ because the data was
regenerated for the new timeline, not because the method changed.

**Limitations.** The model forecasts aggregates, not SKU demand. Holiday effects are measured
in-sample. Injected one-off events are not modelled as recurring.

## 3. Churn prediction

**Label definition.** At cutoff date *T*, a customer is *eligible* if they signed up on or before
*T* and placed at least one revenue order in (*T*−365, *T*]. An eligible customer is **churned**
if they place **no revenue order in (*T*, *T*+90]**. This is an inactivity proxy: the business
has no subscription to cancel.

**Leakage prevention.**
- Features use only information known at *T*: orders, returns and completed deliveries dated on
  or before *T*, plus static sign-up attributes.
- Splits are **out of time**: training cutoffs, then a validation cutoff, then a test cutoff,
  with no overlap between label windows and later feature windows.
- `backend/tests/test_churn_leakage.py` mutates post-cutoff data and asserts that the features
  do not change.

**Features** (15 numeric, 3 categorical, 1 flag): recency, tenure, days since first order;
order counts over 90, 180 and 365 days and lifetime; revenue and AOV over 365 days; 90-day order
trend; average gap between orders; 365-day return rate, discount-order share, late-delivery rate
and distinct categories bought; segment, region, acquisition channel; email opt-in.

**Models.** Logistic regression (scaled, one-hot) and histogram gradient boosting, compared with
a **recency-rule baseline**. Selection uses validation ROC-AUC. The decision threshold maximises
validation F1. Final metrics come from the untouched test cutoff (n = 12,870, base rate 50.1%):

| Model | ROC-AUC | PR-AUC | Brier |
|---|---|---|---|
| **gradient_boosting (selected)** | **0.836** | **0.849** | 0.164 |
| logistic_regression | 0.835 | 0.848 | 0.165 |
| recency_rule_baseline | 0.725 | 0.732 | 0.215 |

At the selected threshold (0.37): precision 0.675, recall 0.846, F1 0.751. Permutation
importance is dominated by recency. The two learned models are almost tied, so the simpler
logistic model would be a defensible choice. Scores (13,210 customers) are risk tiers for
prioritising retention effort, not individual certainties. Churn here is a **proxy label**
(no purchase in the next 90 days), not a contractual cancellation.

## 4. Anomaly detection

**Seasonality-aware residuals.** For each series, a calendar regression (trend, weekday or
weekly structure, yearly Fourier terms, retail events, holidays) estimates the *expected*
value. The residuals are scored with a robust z-score (median/MAD). Points with |z| ≥ 3.5 are
flagged, and consecutive flagged points merge into one **episode**.

- **Daily grain:** company net sales, orders and new customers.
- **Weekly grain** (complete Monday–Sunday weeks only): region, category, region × category,
  and delivery days. Delivery uses an order-weighted mean, and the last 21 days are excluded
  because late deliveries are still arriving.
- **Return rates:** a binomial test per product-month against the product's own baseline,
  with Benjamini–Hochberg FDR control, at least 5 returns, and the z-equivalent used as the score.
- **Severity** by |score|: critical ≥ 8, high ≥ 6, medium ≥ 4.5, otherwise low.
- **Evidence and hypotheses:** each anomaly lists its expected range, the largest contributing
  segments, holidays in the affected countries, concurrent stock-outs compared with the prior
  6 months, and anomalies in related series. These are labelled as *possible explanations*,
  not causes.

**Validation against known truth.** The latest run (event year 2026) found 75 anomalies (7 critical,
14 high, 20 medium, 34 low). It recovered every injected event that is detectable in the data
(`python scripts/model_report.py` repeats this check):

| Injected event | Detection |
|---|---|
| Europe Electronics disruption, 2026-03-10 → 04-13 | Europe/Electronics weekly episode 2026-03-09 → 04-12, z ≈ −8.0 (critical) |
| One-day site outage, 2026-09-16 | Daily orders, z ≈ −10.9 (critical) |
| Headphones defect returns, Jun–Aug 2026 | Monthly return-rate test for the SKU (July), z ≈ 8.6 (critical) |
| Asia Pacific carrier delays, 2026-11-03 → 11-23 | Weekly delivery days 2026-11-02 → 11-22, z ≈ 10.2 (critical) |
| North America Paid Social efficiency drop | Visible in marketing analytics and RCA. Not flagged by the anomaly module, which does not model campaign-level acquisition. |
| Supplier lead-time shock | Visible in inventory health (stock drawn down). Few stock-outs, by design, so no anomaly. |

## 5. Root-cause analysis

`POST /api/v1/rca` compares a target window with a baseline (the previous period, the same
dates a year earlier, or a custom window):

1. Totals for net sales, orders, AOV, customers and margin.
2. **Decomposition** of the change into an order-volume effect, an AOV effect and their interaction
   (additive, so the three terms sum exactly to the change).
3. **Contributions** by region, category, channel, segment, country, region × category and
   product, ranked by absolute change. Shares sum to the total change.
4. **Signals:** stock-outs, marketing spend changes scoped to the region, on-time delivery
   changes and detected anomalies in the window. They are presented as *hypotheses to check*,
   never as proven causes.

Example (Europe, 2026-03-10 → 04-13 vs the prior year): net sales −21.9% (−$96.5k). Electronics
contributes −$158k, Europe × Electronics is the top cell, and the matching anomaly is listed.
This matches the injected event.

## 6. Scenarios (all labelled **HYPOTHETICAL**)

| Scenario | Method | Key assumptions |
|---|---|---|
| Pricing | Constant-elasticity demand, Q₁ = Q₀(1+Δp)^ε, applied to the baseline period. Reports the profit-maximising change within a range. | The user chooses the elasticity; no competitor response; costs unchanged. |
| Marketing | Per-channel log-log response, new customers ∝ spend^b, fitted on monthly history; b clipped to [0, 1]. Shows R². | Diminishing returns; first-90-day value per customer from history. |
| Demand | Selected forecast × (1 + growth) against current inventory cover. | Lead times from supplier data. |
| Retention | Revenue at risk among high-risk customers × assumed save rate. | Save rate is an input, not an estimate. |

Each response carries a `label`, its assumptions and its limitations. The UI shows the label as a
banner.

## 7. Cohorts, RFM and customer flows

- **Cohorts:** customers grouped by first-purchase month; the share with a revenue order in
  each subsequent month. Month 0 is 100% by construction, which is checked by a dbt test.
- **RFM:** quintile scores over the trailing 12 months, mapped to named segments.
- **Flows:** new, returning, reactivated and lapsed customers per month.

## 8. Known limitations

- The data is synthetic. Relationships hold by construction, so model accuracy here overstates
  what real data would allow.
- There is no multi-touch attribution; CAC uses last-touch acquisition channel.
- Currency amounts are modelled in USD; there is no FX layer.
