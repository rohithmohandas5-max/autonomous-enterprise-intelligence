// Create two text parameters in Power BI Desktop (Home > Transform data > Manage parameters):
//   PgServer   e.g. "localhost:5433"   (Docker stack)  or "localhost:5432"
//   PgDatabase e.g. "aeip"
// Connect with the READ-ONLY role (aeip_readonly) when prompted for database credentials.
// Alternative without a database: run  python scripts/export_powerbi.py  and use the CSV queries in csv/.
let
    Source = PostgreSQL.Database(PgServer, PgDatabase)
in
    Source
