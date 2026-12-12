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

**Latest results (whole company):**

| Model | Mean MAPE | 80% coverage | 95% coverage |
|---|---|---|---|
| **calendar_regression (selected)** | **0.119** | 0.80 | 0.94 |
| holt_winters | 0.159 | 0.44 | 0.56 |
| seasonal_naive_364 (baseline) | 0.168 | n/a | n/a |
| seasonal_naive_7 (baseline) | 0.174 | n/a | n/a |

Calendar regression beats both baselines by about 30% in MAPE, and its intervals are close to
nominal coverage. Holt-Winters intervals are badly under-covered. Region-level series are noisier:
calendar regression was selected for three regions (MAPE 0.185–0.234), while Holt-Winters
narrowly won the smallest region (0.351 vs 0.366). The dashboard shows every candidate's metrics
so a reader can see that differences of this size are small.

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
validation F1. Final metrics come from the untouched test cutoff (n = 12,873, base rate 48.8%):

| Model | ROC-AUC | PR-AUC | Brier |
|---|---|---|---|
| **gradient_boosting (selected)** | **0.836** | **0.840** | 0.166 |
| logistic_regression | 0.834 | 0.836 | 0.166 |
| recency_rule_baseline | 0.726 | 0.726 | 0.216 |

At the selected threshold (0.39): precision 0.671, recall 0.851, F1 0.750. Permutation
importance is dominated by recency. The two learned models are almost tied, so the simpler
logistic model would be a defensible choice. Scores (13,310 customers) are risk tiers for
prioritising retention effort, not individual certainties.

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

**Validation against known truth.** The latest run found 60 anomalies (6 critical, 6 high,
6 medium, 42 low). It recovered the injected events that are detectable in the data:

| Injected event | Detection |
|---|---|
| Europe Electronics disruption, Mar–Apr 2025 | Europe/Electronics weekly episode, 2025-03-10 → 04-13, z ≈ −10.1 (critical) |
| One-day site outage, 2025-09-16 | Daily orders and net sales, critical |
| Headphones defect returns, Jun–Aug 2025 | Return-rate test, z ≈ 11.2 (critical) |
| Asia Pacific carrier delays, Nov 2025 | Weekly delivery days, z ≈ 9.9 (critical) |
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

Example (Europe, 2025-03-10 → 04-13 vs the prior year): net sales −25.4%. Electronics
contributes about −$152k, Europe × Electronics is the top cell, and the matching anomaly is
listed. This matches the injected event.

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
