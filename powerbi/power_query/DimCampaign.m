// analytics.dim_campaign  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "dim_campaign"]}[Data]
in
    Data
