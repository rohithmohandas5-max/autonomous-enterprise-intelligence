// analytics.fact_returns  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "fact_returns"]}[Data]
in
    Data
