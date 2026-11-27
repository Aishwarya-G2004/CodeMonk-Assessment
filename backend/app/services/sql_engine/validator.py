"""Static checks on LLM-generated SQL before it reaches the database (defence layer 1 of 2).

Accepts exactly one read-only query (SELECT / set operations, CTEs allowed) whose every table is a
loaded upload table, rejects any write/DDL/session node anywhere in the tree (including inside
CTEs), dangerous functions and row locks; then schema-qualifies tables and caps the row count.
Layer 2 is the executor: READ ONLY transaction + a role that can only SELECT upload tables.
"""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

_FORBIDDEN_NODES = tuple(
    getattr(exp, n)
    for n in (
        "Insert",
        "Update",
        "Delete",
        "Create",
        "Drop",
        "Alter",
        "Command",
        "Merge",
        "Copy",
        "Into",
        "Lock",
        "Set",
        "Transaction",
        "Commit",
        "Rollback",
        "Grant",
        "Use",
        "Pragma",
        "TruncateTable",
    )
    if hasattr(exp, n)
)
_FORBIDDEN_FUNCTION_PREFIXES = ("pg_", "lo_", "dblink", "query_to_xml", "table_to_xml", "cursor_to_xml")
_FORBIDDEN_FUNCTIONS = {"set_config", "current_setting", "version", "inet_server_addr", "txid_current"}
# sqlglot parses generate_series in FROM as ExplodingGenerateSeries.
_ALLOWED_TABLE_FUNCTIONS = {"generate_series", "exploding_generate_series"}
_ROOT_TYPES = (exp.Select, exp.Union, exp.Intersect, exp.Except)


class SqlValidationError(Exception):
    """The query is not allowed; the message is safe to show to the model for self-correction."""


@dataclass(frozen=True)
class ValidatedSql:
    sql: str
    tables: list[str]
    row_cap: int


def _function_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.this).lower()
    return (node.sql_name() if hasattr(node, "sql_name") else type(node).__name__).lower()


def validate_sql(sql: str, *, allowed_tables: set[str], schema: str, row_cap: int) -> ValidatedSql:
    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        raise SqlValidationError("The query is empty.")
    try:
        statements = [s for s in sqlglot.parse(text, read="postgres") if s is not None]
    except ParseError as exc:
        raise SqlValidationError(f"The SQL could not be parsed: {str(exc).splitlines()[0][:200]}") from exc
    if len(statements) != 1:
        raise SqlValidationError("Exactly one SQL statement is allowed.")
    tree = statements[0]
    if not isinstance(tree, _ROOT_TYPES):
        raise SqlValidationError("Only SELECT queries are allowed.")

    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise SqlValidationError(f"{type(node).__name__} is not allowed; only read-only SELECT queries.")
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name.startswith(_FORBIDDEN_FUNCTION_PREFIXES) or name in _FORBIDDEN_FUNCTIONS:
                raise SqlValidationError(f"The function {name}() is not allowed.")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    used: set[str] = set()
    for table in tree.find_all(exp.Table):
        name, db = table.name.lower(), (table.db or "").lower()
        if not name:  # table function in FROM, e.g. generate_series(...)
            func = table.this
            fname = _function_name(func) if isinstance(func, exp.Expression) else ""
            if fname not in _ALLOWED_TABLE_FUNCTIONS:
                raise SqlValidationError(f"The table function {fname or '?'}() is not allowed.")
            continue
        if table.catalog:
            raise SqlValidationError("Cross-database references are not allowed.")
        if not db and name in cte_names:
            continue
        if db and db != schema.lower():
            raise SqlValidationError(f"Only tables in the {schema} schema can be queried (got {db}.{name}).")
        if name not in allowed_tables:
            raise SqlValidationError(
                f"Unknown table '{name}'. Available tables: {', '.join(sorted(allowed_tables))}."
            )
        table.set("db", exp.to_identifier(schema))  # always schema-qualify
        used.add(name)
    if not used:
        raise SqlValidationError("The query must read from at least one uploaded table.")

    # Cap the rows the database returns (cap + 1 lets the executor detect truncation).
    limit = tree.args.get("limit")
    current = None
    if limit is not None:
        try:
            current = int(limit.expression.this) if limit.expression else None
        except (AttributeError, TypeError, ValueError):
            current = None
    if current is None or current > row_cap:
        tree = tree.limit(row_cap + 1, copy=False)

    return ValidatedSql(sql=tree.sql(dialect="postgres", pretty=True), tables=sorted(used), row_cap=row_cap)
