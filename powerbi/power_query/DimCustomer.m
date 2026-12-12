// analytics.dim_customer  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "dim_customer"]}[Data]
in
    Data
