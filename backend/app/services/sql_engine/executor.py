"""Run validated SQL safely (defence layer 2 of 2).

Every query runs in its own transaction that is:
  - READ ONLY (Postgres rejects any write, whatever the SQL says),
  - executed as the NOLOGIN reader role (SELECT on upload tables only; no app tables),
  - bounded by a statement timeout, with search_path pinned to the upload schema,
and is always rolled back. Rows are fetched up to cap + 1 to report truncation.
"""

import time
from dataclasses import dataclass
from typing import Any

import psycopg
from sqlalchemy.engine import Engine

from app.core.config import Settings
from app.services.sql_engine.validator import ValidatedSql


class SqlExecutionError(Exception):
    """The database rejected or aborted the query; message is the Postgres error text."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    elapsed_ms: int


def _quote(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def execute_readonly(engine: Engine, validated: ValidatedSql, settings: Settings) -> QueryResult:
    started = time.monotonic()
    with engine.connect() as conn:
        raw: psycopg.Connection = conn.connection.driver_connection  # type: ignore[assignment]
        try:
            with raw.transaction(force_rollback=True), raw.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute(f"SET LOCAL statement_timeout = {int(settings.sql_statement_timeout_ms)}")
                cur.execute(f"SET LOCAL ROLE {_quote(settings.sql_reader_role)}")
                cur.execute(f"SET LOCAL search_path = {_quote(settings.uploaded_tables_schema)}")
                cur.execute(validated.sql)  # no parameters: '%' in LIKE patterns stays literal
                columns = [d.name for d in cur.description or []]
                fetched = cur.fetchmany(validated.row_cap + 1)
        except psycopg.errors.QueryCanceled as exc:
            raise SqlExecutionError(
                f"The query took longer than {settings.sql_statement_timeout_ms / 1000:.0f}s and was stopped."
            ) from exc
        except psycopg.Error as exc:
            diag = getattr(exc, "diag", None)
            message = (diag.message_primary if diag and diag.message_primary else str(exc)).strip()
            hint = diag.message_hint if diag and diag.message_hint else None
            raise SqlExecutionError(f"{message}{f' (hint: {hint})' if hint else ''}") from exc
    truncated = len(fetched) > validated.row_cap
    rows = [list(r) for r in fetched[: validated.row_cap]]
    return QueryResult(columns, rows, truncated, int((time.monotonic() - started) * 1000))
