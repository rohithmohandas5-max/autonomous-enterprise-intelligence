// analytics.dim_supplier  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "dim_supplier"]}[Data]
in
    Data
