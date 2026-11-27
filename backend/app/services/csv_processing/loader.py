"""Create a typed table in the uploaded-data schema from a parsed CSV and bulk-load it with COPY.

Uploading a CSV whose table name already exists replaces that table (a corrected/updated
export of the same data) rather than creating `orders_2`; identical content is caught earlier
by the SHA-256 duplicate check.
"""

import logging
from dataclasses import dataclass, field

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import DataTable, File
from app.services.csv_processing.naming import table_name_from_filename
from app.services.csv_processing.relationships import refresh_relationships
from app.services.csv_processing.schema import ParsedCsv, detect_primary_key, parse_csv

log = logging.getLogger(__name__)


@dataclass
class CsvLoadResult:
    table: DataTable
    replaced_tables: list[str] = field(default_factory=list)
    # Originals of replaced uploads; deleted from disk only after the transaction commits.
    orphaned_storage_keys: list[str] = field(default_factory=list)


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def qualified(name: str) -> str:
    return f"{quote_ident(get_settings().uploaded_tables_schema)}.{quote_ident(name)}"


def drop_physical_table(session: Session, physical_name: str) -> None:
    session.execute(text(f"DROP TABLE IF EXISTS {qualified(physical_name)}"))


def _create_and_copy(session: Session, physical: str, parsed: ParsedCsv, primary_key: str | None) -> None:
    col_defs = [
        f"{quote_ident(c.name)} {c.sql_type}{'' if c.nullable else ' NOT NULL'}" for c in parsed.columns
    ]
    if primary_key:
        col_defs.append(f"PRIMARY KEY ({quote_ident(primary_key)})")
    session.execute(text(f"CREATE TABLE {qualified(physical)} ({', '.join(col_defs)})"))

    cols = ", ".join(quote_ident(c.name) for c in parsed.columns)
    # Same transaction as the ORM session, so a failure rolls back the table and catalog together.
    raw = session.connection().connection.driver_connection
    with raw.cursor() as cur, cur.copy(f"COPY {qualified(physical)} ({cols}) FROM STDIN") as copy:
        for row in parsed.rows:
            copy.write_row(row)  # strings in COPY text format; Postgres parses them to the column types

    # LLM-generated SQL runs as the reader role: give it read access to this table only.
    reader = quote_ident(get_settings().sql_reader_role)
    session.execute(
        text(f"GRANT USAGE ON SCHEMA {quote_ident(get_settings().uploaded_tables_schema)} TO {reader}")
    )
    session.execute(text(f"GRANT SELECT ON {qualified(physical)} TO {reader}"))

    # Index other id-like columns: they are the join keys.
    for c in parsed.columns:
        if c.name != primary_key and (c.name == "id" or c.name.endswith("_id")):
            session.execute(
                text(
                    f"CREATE INDEX {quote_ident(f'ix_{physical}_{c.name}'[:63])} "
                    f"ON {qualified(physical)} ({quote_ident(c.name)})"
                )
            )


def load_csv(session: Session, file: File, data: bytes) -> CsvLoadResult:
    """Parse the CSV, (re)create its table, load the rows and refresh relationships."""
    parsed = parse_csv(data, file.original_filename)
    name = table_name_from_filename(file.original_filename)
    replaced: list[str] = []
    orphaned: list[str] = []

    existing = session.scalar(select(DataTable).where(DataTable.name == name))
    if existing is not None:
        log.info("Replacing table %s (file %s) with new upload %s", name, existing.file_id, file.id)
        drop_physical_table(session, existing.physical_name)
        old_file = session.get(File, existing.file_id)
        session.delete(existing)
        if old_file is not None:
            orphaned.append(old_file.storage_key)
            session.delete(old_file)  # its catalog/relationships cascade
        session.flush()
        replaced.append(name)

    primary_key = detect_primary_key(parsed.columns, name)
    _create_and_copy(session, name, parsed, primary_key)
    table = DataTable(
        file_id=file.id,
        name=name,
        physical_name=name,
        row_count=len(parsed.rows),
        columns=[c.as_catalog() for c in parsed.columns],
        primary_key=primary_key,
    )
    session.add(table)
    session.flush()
    refresh_relationships(session)
    return CsvLoadResult(table=table, replaced_tables=replaced, orphaned_storage_keys=orphaned)
