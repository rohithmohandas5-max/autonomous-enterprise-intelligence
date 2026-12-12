// analytics.fact_marketing_spend  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "fact_marketing_spend"]}[Data]
in
    Data
