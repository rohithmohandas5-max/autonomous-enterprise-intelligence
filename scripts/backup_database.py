"""Back up the AEIP database, verify the archive and (optionally) prove it restores.

    python scripts/backup_database.py --out D:/AEIP_Backups                 # dump + catalogue check + SHA-256
    python scripts/backup_database.py --out D:/AEIP_Backups --verify-restore  # + restore into a disposable DB

Credentials come from libpq (PGPASSFILE / %APPDATA%\\postgresql\\pgpass.conf) or PGPASSWORD; nothing is
printed. ``--verify-restore`` needs a role allowed to CREATE DATABASE (``--admin-user``, default
``postgres``). It restores into ``<db>_restore_verify_<timestamp>``, compares the row count of every
table and the net-sales total with the source, writes the result into the manifest and drops the
disposable database. The source database is only read.

PostgreSQL client binaries are taken from --pg-bin, $PG_BIN or PATH.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SCHEMAS = ("raw", "staging", "intermediate", "analytics", "ml", "ops")


def _bin(pg_bin: str | None, name: str) -> str:
    exe = name + (".exe" if os.name == "nt" else "")
    if pg_bin:
        return str(Path(pg_bin) / exe)
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"{name} not found: pass --pg-bin or set PG_BIN")
    return found


def _run(args: list[str], **kw) -> subprocess.CompletedProcess:
    """Run a PostgreSQL client binary (argument list, never a shell)."""
    return subprocess.run(args, **kw)  # noqa: S603


def _psql(a, db: str, sql: str, user: str | None = None) -> str:
    out = _run([_bin(a.pg_bin, "psql"), "-h", a.host, "-p", str(a.port), "-U", user or a.user, "-d", db,
                          "-XAtqc", sql], check=True, capture_output=True, text=True)
    return out.stdout.strip()


def _counts(a, db: str) -> dict[str, int]:
    tables = _psql(a, db, f"""SELECT n.nspname || '.' || c.relname FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p')
        AND n.nspname IN ({", ".join(f"'{s}'" for s in SCHEMAS)}) ORDER BY 1""").splitlines()
    if not tables:
        return {}
    union = " UNION ALL ".join(f"SELECT '{t}', count(*) FROM {t}" for t in tables)
    return {t: int(n) for t, n in (line.split("|") for line in _psql(a, db, union).splitlines())}


def _net_sales(a, db: str) -> str:
    return _psql(a, db, "SELECT coalesce(sum(net_sales), 0) FROM analytics.fact_sales "
                        "WHERE is_revenue_order")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--db", default=os.environ.get("POSTGRES_DB", "aeip"))
    p.add_argument("--user", default=os.environ.get("POSTGRES_USER", "aeip"))
    p.add_argument("--host", default=os.environ.get("POSTGRES_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.environ.get("POSTGRES_PORT", "5432")))
    p.add_argument("--pg-bin", default=os.environ.get("PG_BIN"))
    p.add_argument("--verify-restore", action="store_true")
    p.add_argument("--admin-user", default="postgres", help="role used to create/drop the disposable database")
    a = p.parse_args()
    for name in (a.db, a.user, a.admin_user):  # interpolated into SQL identifiers below
        if not name.replace("_", "").isalnum():
            raise SystemExit(f"Invalid identifier: {name!r}")

    a.out.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    dump = a.out / f"{a.db}-full-{ts}.dump"
    listing = dump.with_suffix(".list")
    _run([_bin(a.pg_bin, "pg_dump"), "-h", a.host, "-p", str(a.port), "-U", a.user, "-d", a.db,
                    "-Fc", "-Z", "6", "-f", str(dump)], check=True)
    cat = _run([_bin(a.pg_bin, "pg_restore"), "-l", str(dump)],
                         check=True, capture_output=True, text=True)
    listing.write_text(cat.stdout, encoding="utf-8")
    entries = [ln for ln in cat.stdout.splitlines() if ln and not ln.startswith(";")]
    table_data = sum(1 for ln in entries if " TABLE DATA " in ln)
    sha = hashlib.sha256(dump.read_bytes()).hexdigest()
    lines = [
        "AEIP BACKUP MANIFEST", "====================",
        f"Backup timestamp:  {ts} (local)",
        f"Database:          {a.db} on {a.host}:{a.port} (dumped as {a.user})",
        f"Server version:    {_psql(a, a.db, 'SHOW server_version')}",
        "Format:            pg_dump custom (-Fc, -Z 6), schema + data",
        f"File:              {dump} ({dump.stat().st_size} bytes)",
        f"SHA-256:           {sha}",
        f"Catalogue:         {listing.name}: {len(entries)} entries, {table_data} TABLE DATA (pg_restore -l PASSED)",
        f"Source net sales USD:  {_net_sales(a, a.db)}",
        "Not included:      cluster roles and passwords (recreated by data_pipeline/bootstrap.py from .env).",
    ]
    if a.verify_restore:
        target = f"{a.db}_restore_verify_{ts.replace('-', '_')}"
        _psql(a, "postgres", f'CREATE DATABASE "{target}" OWNER "{a.user}"', a.admin_user)
        try:
            _run([_bin(a.pg_bin, "pg_restore"), "-h", a.host, "-p", str(a.port), "-U", a.admin_user,
                            "-d", target, "-j", "4", "--exit-on-error", "--no-owner", f"--role={a.user}", str(dump)],
                           check=True)
            src, dst = _counts(a, a.db), _counts(a, target)
            same = [t for t in dst if src.get(t) == dst[t]]
            diff = [f"{t}: source={src.get(t)} restored={dst.get(t)}" for t in sorted(src.keys() | dst.keys())
                    if src.get(t) != dst.get(t)]
            for table in ("analytics.fact_sales", "analytics.fact_orders", "ops.alembic_version", "ops.report_runs",
                          "ml.model_runs", "ops.app_users", "ops.auth_sessions"):
                if table not in dst:
                    diff.append(f"Missing required table {table}")
            revision = "SELECT version_num FROM ops.alembic_version"
            source_rev = _psql(a, a.db, revision)
            if not source_rev or source_rev != _psql(a, target, revision):
                diff.append("Migration mismatch")
            lines.append(f"Migration:         {source_rev}")
            ns_src, ns_dst = _net_sales(a, a.db), _net_sales(a, target)
            ok = not diff and ns_src == ns_dst
            lines += [f"Restore test:      {'PASSED' if ok else 'FAILED'} - restored into disposable {target}; "
                      f"{len(same)}/{len(dst)} tables with identical row counts; net sales {ns_dst} "
                      f"({'identical' if ns_src == ns_dst else 'DIFFERENT'})."]
            lines += [f"  differs: {d}" for d in diff]
        finally:
            _psql(a, "postgres", f'DROP DATABASE IF EXISTS "{target}"', a.admin_user)
            lines.append(f"                   Disposable database {target} dropped; the source was only read.")
    manifest = a.out / f"BACKUP_MANIFEST-{ts}.txt"
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if all("FAILED" not in ln for ln in lines) else 1


if __name__ == "__main__":
    sys.exit(main())
