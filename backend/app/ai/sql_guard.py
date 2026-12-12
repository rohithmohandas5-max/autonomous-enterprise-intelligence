"""AST-based validation for untrusted SQL (LLM-generated or typed by a user).

This is one layer of defence in depth. The others are: a database role that can only SELECT
from ``analytics`` and ``ml`` and defaults to read-only transactions, ``SET TRANSACTION READ
ONLY`` per query, a statement timeout, and a result-row cap. The guard never relies on the LLM
following instructions.

Rules enforced here
1. Size limit; must parse as PostgreSQL; exactly one statement.
2. Root must be a query (SELECT or a set operation of SELECTs, optionally with CTEs).
3. No DML/DDL/command nodes anywhere in the tree (catches data-modifying CTEs, SELECT INTO,
   FOR UPDATE locks, COPY, SET, EXPLAIN ANALYZE ...).
4. Every referenced table must be a known table in an allowed schema (CTE names excepted).
5. Functions must be on an allowlist (blocks pg_sleep, pg_read_file, dblink, set_config,
   lo_import, generate_series, query_to_xml, ...).
6. A LIMIT no larger than the configured maximum is enforced on the outermost query.
The SQL that runs is regenerated from the validated AST, so comments and tricks hidden in the
original text are discarded.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

MAX_SQL_LENGTH = 20_000
ALLOWED_SCHEMAS = frozenset({"analytics", "ml"})

FORBIDDEN_NODE_TYPES: tuple[type[exp.Expression], ...] = tuple(
    t for t in (
        getattr(exp, name, None) for name in (
            "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable", "TruncateTable",
            "Command", "Into", "Lock", "Transaction", "Commit", "Rollback", "Copy", "Set", "Grant", "Revoke",
            "Use", "Pragma", "Analyze", "LoadData", "Describe", "Show", "Comment", "Refresh", "Cache", "Uncache",
            "Kill", "Execute",
        )
    ) if t is not None
)

# Functions sqlglot does not model as a typed expression arrive as exp.Anonymous; only these names pass.
ANONYMOUS_FUNCTION_ALLOWLIST = frozenset({
    "date_part", "make_date", "make_interval", "age", "to_date", "to_timestamp", "percentile_cont", "percentile_disc",
    "mode", "width_bucket", "regr_slope", "regr_intercept", "regr_r2", "corr", "covar_samp", "covar_pop",
    "stddev_samp", "stddev_pop", "var_samp", "var_pop", "bool_and", "bool_or", "every", "string_agg", "initcap",
    "btrim", "ltrim", "rtrim", "split_part", "strpos", "justify_days", "cbrt", "trunc", "div", "mod", "random",
    "ntile", "cume_dist", "percent_rank", "nth_value", "date_bin", "isfinite", "jsonb_array_length",
    "jsonb_extract_path_text", "jsonb_array_elements_text", "array_length", "cardinality",
})
DENIED_FUNCTION_SUBSTRINGS = ("pg_", "lo_", "dblink", "file", "set_config", "current_setting", "query_to",
                              "xml", "copy", "advisory", "txid", "nextval", "setval", "currval", "sleep")
DENIED_TYPED_FUNCTIONS = frozenset({"generateseries", "explodingGenerateSeries".lower(), "unnest", "sequence"})


class SqlValidationError(ValueError):
    def __init__(self, reason: str, code: str = "invalid_sql"):
        super().__init__(reason)
        self.reason = reason
        self.code = code


@dataclass(frozen=True)
class ValidatedQuery:
    original_sql: str
    safe_sql: str
    tables: tuple[str, ...]
    limit: int
    limit_was_added: bool


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    return node.key.lower()


def validate_sql(sql: str, known_tables: dict[str, set[str]], max_rows: int = 500) -> ValidatedQuery:
    """Validate ``sql``. ``known_tables`` maps schema -> table names that exist and may be read."""
    if not sql or not sql.strip():
        raise SqlValidationError("Empty query", "empty")
    if len(sql) > MAX_SQL_LENGTH:
        raise SqlValidationError(f"Query exceeds {MAX_SQL_LENGTH} characters", "too_long")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except ParseError as exc:
        raise SqlValidationError(f"Query could not be parsed as PostgreSQL: {str(exc).splitlines()[0][:200]}",
                                 "parse_error") from exc
    if len(statements) != 1:
        raise SqlValidationError("Exactly one SQL statement is allowed", "multiple_statements")
    root = statements[0]
    if not isinstance(root, exp.Query):
        raise SqlValidationError(f"Only SELECT queries are allowed (got {root.key.upper()})", "not_select")

    for node in root.walk():
        if isinstance(node, FORBIDDEN_NODE_TYPES):
            raise SqlValidationError(f"Forbidden operation in query: {node.key.upper()}", "forbidden_operation")

    cte_names = {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE)}
    allowed = {s: {t.lower() for t in ts} for s, ts in known_tables.items() if s in ALLOWED_SCHEMAS}
    referenced: set[str] = set()
    for table in root.find_all(exp.Table):
        name = (table.name or "").lower()
        schema = (table.db or "").lower()
        if table.catalog:
            raise SqlValidationError("Cross-database references are not allowed", "forbidden_table")
        if isinstance(table.this, exp.Func):
            raise SqlValidationError("Table functions are not allowed in FROM", "forbidden_function")
        if not schema and name in cte_names:
            continue
        if not schema:
            matches = [s for s, ts in allowed.items() if name in ts]
            if len(matches) != 1:
                raise SqlValidationError(f"Unknown or ambiguous table '{name}'. Use schema-qualified names "
                                         f"from: {', '.join(sorted(ALLOWED_SCHEMAS))}", "forbidden_table")
            schema = matches[0]
            table.set("db", exp.to_identifier(schema))
        if schema not in allowed:
            raise SqlValidationError(f"Schema '{schema}' is not accessible", "forbidden_schema")
        if name not in allowed[schema]:
            raise SqlValidationError(f"Table '{schema}.{name}' is not accessible", "forbidden_table")
        referenced.add(f"{schema}.{name}")

    for func in root.find_all(exp.Func):
        fname = _function_name(func)
        if any(bad in fname for bad in DENIED_FUNCTION_SUBSTRINGS) or fname in DENIED_TYPED_FUNCTIONS:
            raise SqlValidationError(f"Function '{fname}' is not allowed", "forbidden_function")
        if isinstance(func, exp.Anonymous) and fname not in ANONYMOUS_FUNCTION_ALLOWLIST:
            raise SqlValidationError(f"Function '{fname}' is not on the allowlist", "forbidden_function")

    limit_added = False
    if isinstance(root, exp.Select):
        current = root.args.get("limit")
        value = None
        if current is not None:
            expr = current.expression if isinstance(current, exp.Limit) else None
            if isinstance(expr, exp.Literal) and expr.is_int:
                value = int(expr.this)
        if value is None or value > max_rows:
            root = root.limit(max_rows, copy=False)
            limit_added = True
        safe = root.sql(dialect="postgres")
    else:  # set operations: wrap so the cap applies to the combined result
        safe = f"SELECT * FROM ({root.sql(dialect='postgres')}) AS guarded_query LIMIT {int(max_rows)}"
        limit_added = True
    return ValidatedQuery(sql, safe, tuple(sorted(referenced)), max_rows, limit_added)
