// analytics.fact_orders  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "fact_orders"]}[Data]
in
    Data
