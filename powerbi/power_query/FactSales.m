// analytics.fact_sales  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "fact_sales"]}[Data]
in
    Data
