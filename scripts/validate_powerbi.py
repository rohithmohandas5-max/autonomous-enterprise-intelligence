"""Check the Power BI assets against the warehouse, through the read-only role.

    python scripts/validate_powerbi.py

For every ``powerbi/power_query/*.m`` query:
- the referenced ``Schema``/``Item`` table exists
- embedded ``Value.NativeQuery`` SQL runs (with ``LIMIT 0``)
- every column named in ``Table.TransformColumnTypes`` exists in the result.

For ``powerbi/measures.dax``:
- every ``Query[column]`` reference names a known query and an existing column
- every ``[Measure]`` reference is defined in the file.

This validates the assets. It does not create a ``.pbix``: that is done in Power BI Desktop
(see docs/POWER_BI_GUIDE.md). Exit code 0 only when every check passes.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from sqlalchemy import text  # noqa: E402

from app.database.session import get_readonly_engine  # noqa: E402

PQ = ROOT / "powerbi" / "power_query"
DAX = ROOT / "powerbi" / "measures.dax"
SKIP = {"_Parameters", "FactSales_FromCsv"}  # source template and CSV variant (no warehouse table)

ITEM = re.compile(r'Schema\s*=\s*"(\w+)",\s*Item\s*=\s*"(\w+)"')
NATIVE = re.compile(r'Value\.NativeQuery\(\s*Source,\s*"(.*?)"\s*,', re.S)
TYPED = re.compile(r'\{\s*"(\w+)"\s*,\s*(?:type|Int64\.Type|Currency\.Type|Percentage\.Type)')
DAX_COL = re.compile(r"\b([A-Z][A-Za-z]+)\[([a-z_0-9]+)\]")
DAX_DEF = re.compile(r"^([A-Za-z][^=\n/]*?)\s*=", re.M)
DAX_REF = re.compile(r"(?<![\w\]])\[([^\]\n]+)\]")


def _columns(conn, m_source: str) -> list[str]:
    if (m := NATIVE.search(m_source)):
        sql = m.group(1).replace('""', '"')
        res = conn.execute(text(f"SELECT * FROM ({sql}) q LIMIT 0"))
        return list(res.keys())
    if (m := ITEM.search(m_source)):
        schema, table = m.groups()
        rows = conn.execute(text("""SELECT column_name FROM information_schema.columns
                                    WHERE table_schema = :s AND table_name = :t ORDER BY ordinal_position"""),
                            {"s": schema, "t": table}).scalars().all()
        if not rows:
            raise LookupError(f"table {schema}.{table} not found")
        return list(rows)
    raise LookupError("no table reference or native query")


def main() -> int:
    problems: list[str] = []
    queries: dict[str, list[str]] = {}
    with get_readonly_engine().connect() as conn:
        for f in sorted(PQ.glob("*.m")):
            if f.stem in SKIP:
                continue
            src = f.read_text(encoding="utf-8")
            try:
                cols = _columns(conn, src)
            except Exception as exc:  # noqa: BLE001 - report every failing query
                conn.rollback()
                problems.append(f"{f.name}: {str(exc).splitlines()[0]}")
                continue
            queries[f.stem] = cols
            for col in TYPED.findall(src):
                if col not in cols:
                    problems.append(f"{f.name}: typed column {col!r} not in the result")

    dax = DAX.read_text(encoding="utf-8")
    code = "\n".join(line.split("//", 1)[0] for line in dax.splitlines())
    col_refs = DAX_COL.findall(code)
    for table, col in sorted(set(col_refs)):
        if table not in queries:
            problems.append(f"measures.dax: unknown query {table!r} (in {table}[{col}])")
        elif col not in queries[table]:
            problems.append(f"measures.dax: column {table}[{col}] does not exist")
    defined = {d.strip() for d in DAX_DEF.findall(code) if not d.strip().startswith(("VAR", "RETURN"))}
    stripped = DAX_COL.sub("", code)
    for ref in sorted(set(DAX_REF.findall(stripped))):
        if ref not in defined:
            problems.append(f"measures.dax: measure [{ref}] is not defined")

    print(f"Power Query queries checked: {len(queries)} ({sum(len(c) for c in queries.values())} columns)")
    print(f"DAX: {len(defined)} measures defined, {len(set(col_refs))} column references")
    if problems:
        print("POWER BI VALIDATION FAILED:")
        for p in problems:
            print("  " + p)
        return 1
    print("POWER BI VALIDATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
