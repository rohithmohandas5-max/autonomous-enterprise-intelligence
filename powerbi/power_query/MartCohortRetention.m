// analytics.mart_cohort_retention  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "mart_cohort_retention"]}[Data]
in
    Data
