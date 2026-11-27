"""The table catalog given to the SQL generator: tables, typed columns, value lists, join paths.

Built from what ingestion recorded (data_tables, table_relationships), so it always reflects
exactly what is loaded. Column value lists and ranges let the model use exact spellings
('Delivered', 'Platinum') and sensible date filters instead of guessing.
"""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.models import DataTable, TableRelationship


@dataclass
class CatalogTable:
    name: str
    source_file: str
    row_count: int
    primary_key: str | None
    columns: list[dict]

    @property
    def column_names(self) -> set[str]:
        return {c["name"] for c in self.columns}


@dataclass
class Join:
    child_table: str
    child_column: str
    parent_table: str
    parent_column: str

    def sql(self) -> str:
        return f"{self.child_table}.{self.child_column} = {self.parent_table}.{self.parent_column}"


@dataclass
class Catalog:
    schema: str
    tables: dict[str, CatalogTable] = field(default_factory=dict)
    joins: list[Join] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.tables

    def identifiers(self) -> set[str]:
        """Table and column names (used to recognise documents that describe these tables)."""
        names = set(self.tables)
        for t in self.tables.values():
            names |= t.column_names
        return names

    def describe(self) -> str:
        lines = [f'PostgreSQL schema "{self.schema}". Tables:']
        for t in self.tables.values():
            lines.append("")
            lines.append(f"TABLE {self.schema}.{t.name}  -- {t.row_count} rows, from file {t.source_file}")
            if t.primary_key:
                lines.append(f"  PRIMARY KEY {t.primary_key}")
            fk = {j.child_column: j for j in self.joins if j.child_table == t.name}
            for c in t.columns:
                parts = [f"  - {c['name']} {c['sql_type']}"]
                if c["name"] in fk:
                    j = fk[c["name"]]
                    parts.append(f"-> {j.parent_table}.{j.parent_column}")
                if c.get("nullable"):
                    parts.append("(nullable)")
                is_key = c["name"] == t.primary_key or c["name"] in fk
                if c.get("enum_values") and not is_key:
                    parts.append("values: " + ", ".join(f"'{v}'" for v in c["enum_values"]))
                elif c.get("min") is not None:
                    parts.append(f"range {c['min']} .. {c['max']}")
                elif c.get("sample_values"):
                    parts.append("e.g. " + ", ".join(f"'{v}'" for v in c["sample_values"][:3]))
                lines.append(" ".join(parts))
        if self.joins:
            lines += ["", "JOIN PATHS (verified foreign keys; join only on these):"]
            lines += [f"  {j.sql()}" for j in self.joins]
        return "\n".join(lines)


def load_catalog(session: Session) -> Catalog:
    settings = get_settings()
    tables = list(
        session.scalars(select(DataTable).options(selectinload(DataTable.file)).order_by(DataTable.name))
    )
    by_id = {t.id: t.name for t in tables}
    catalog = Catalog(schema=settings.uploaded_tables_schema)
    for t in tables:
        catalog.tables[t.name] = CatalogTable(
            name=t.name,
            source_file=t.file.original_filename,
            row_count=t.row_count,
            primary_key=t.primary_key,
            columns=t.columns,
        )
    for r in session.scalars(select(TableRelationship)):
        catalog.joins.append(
            Join(by_id[r.child_table_id], r.child_column, by_id[r.parent_table_id], r.parent_column)
        )
    catalog.joins.sort(key=lambda j: (j.child_table, j.child_column))
    return catalog
