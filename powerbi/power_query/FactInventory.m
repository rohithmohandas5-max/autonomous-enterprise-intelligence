// analytics.fact_inventory_snapshots  (synthetic business data)
let
    Source = PostgreSQL.Database(PgServer, PgDatabase),
    Data = Source{[Schema = "analytics", Item = "fact_inventory_snapshots"]}[Data]
in
    Data
