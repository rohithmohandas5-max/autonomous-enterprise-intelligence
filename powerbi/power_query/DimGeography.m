// analytics.dim_geography  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "dim_geography"]}[Data]
in
    Data
