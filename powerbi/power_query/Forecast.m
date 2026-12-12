// Selected forecast model output (PREDICTIONS, not observations).
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Query = Value.NativeQuery(Source, "
        SELECT f.metric, f.forecast_date, f.point_type, f.actual, f.predicted, f.lower_80, f.upper_80, f.lower_95, f.upper_95,
               r.model_name
        FROM ml.forecast_points f JOIN ml.model_runs r USING (model_run_id)
        WHERE r.is_selected", null, [EnableFolding = false]),
    Typed = Table.TransformColumnTypes(Query, {{"forecast_date", type date}, {"predicted", type number}, {"actual", type number},
        {"lower_80", type number}, {"upper_80", type number}, {"lower_95", type number}, {"upper_95", type number}})
in
    Typed
