// analytics.dim_date  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "dim_date"]}[Data]
in
    Data
