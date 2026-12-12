// analytics.dim_product  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "dim_product"]}[Data]
in
    Data
