#!/bin/sh
# Bootstraps the database (migrations, roles), builds the warehouse on first start, then runs the API.
set -e

echo "Waiting for PostgreSQL at ${POSTGRES_HOST}:${POSTGRES_PORT}..."
python - <<'PY'
import os
import time

import psycopg

for attempt in range(60):
    try:
        psycopg.connect(host=os.environ["POSTGRES_HOST"], port=os.environ.get("POSTGRES_PORT", "5432"),
                        user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"],
                        dbname=os.environ["POSTGRES_DB"], connect_timeout=3).close()
        break
    except Exception:
        time.sleep(2)
else:
    raise SystemExit("PostgreSQL did not become available")
PY

if [ "${RUN_PIPELINE_ON_START:-true}" = "true" ]; then
  echo "Building the warehouse if it is empty (the first start takes several minutes)..."
  python scripts/run_pipeline.py --if-empty --trigger container-start
else
  python scripts/run_pipeline.py --bootstrap-only
fi

exec "$@"
