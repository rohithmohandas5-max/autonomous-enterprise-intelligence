// analytics.mart_monthly_kpis  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "mart_monthly_kpis"]}[Data]
in
    Data
