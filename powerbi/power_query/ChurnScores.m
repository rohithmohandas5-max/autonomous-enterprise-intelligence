// Churn probabilities from the selected model (PREDICTIONS).
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Query = Value.NativeQuery(Source, "
        SELECT s.customer_id, s.as_of_date, s.churn_probability, s.risk_tier, s.recency_days, s.orders_365d, s.revenue_365d
        FROM ml.churn_scores s JOIN ml.model_runs r USING (model_run_id)
        WHERE r.is_selected", null, [EnableFolding = false])
in
    Query
