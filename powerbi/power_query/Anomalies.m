let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Query = Value.NativeQuery(Source, "
        SELECT a.metric, a.grain, a.dimension, a.dimension_value, a.period_start, a.period_end, a.observed, a.expected,
               a.lower_bound, a.upper_bound, a.score, a.direction, a.severity
        FROM ml.anomalies a JOIN ml.model_runs r USING (model_run_id)
        WHERE r.is_selected", null, [EnableFolding = false])
in
    Query
