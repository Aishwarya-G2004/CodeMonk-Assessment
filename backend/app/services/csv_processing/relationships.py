"""Infer foreign keys between uploaded tables from naming *and* the data itself.

A column child.c is linked to parent.pk when
  1. the names agree: c == pk (orders.customer_id -> customers.customer_id), or the parent key
     is a bare "id" and c == "<singular parent>_id" (orders.customer_id -> customers.id); and
  2. the types are compatible; and
  3. the values agree: at least MIN_MATCH_RATIO of the child's distinct non-null values exist in
     the parent key (checked with SQL against the loaded data).
Name agreement alone is never enough, and value overlap alone is not either (it would link any
two integer columns), which keeps false joins out of the catalog given to the SQL generator.
"""

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.models import DataTable, TableRelationship
from app.services.csv_processing.naming import singular

MIN_MATCH_RATIO = 0.95
_TYPE_FAMILY = {"integer": "num", "numeric": "num", "text": "text", "date": "date", "timestamp": "date"}


def _name_rule(child_col: str, parent: DataTable) -> str | None:
    pk = parent.primary_key
    if pk is None:
        return None
    if child_col == pk:
        return "same_name"
    if pk == "id" and child_col == f"{singular(parent.name)}_id":
        return "table_name_id"
    return None


def _columns(table: DataTable) -> dict[str, dict]:
    return {c["name"]: c for c in table.columns}


def _match_stats(session: Session, child: DataTable, col: str, parent: DataTable) -> tuple[int, int]:
    from app.services.csv_processing.loader import qualified, quote_ident

    pk = parent.primary_key
    assert pk is not None
    row = session.execute(
        text(
            f"SELECT count(DISTINCT c.{quote_ident(col)}), "
            f"count(DISTINCT c.{quote_ident(col)}) FILTER (WHERE p.{quote_ident(pk)} IS NOT NULL) "
            f"FROM {qualified(child.physical_name)} c "
            f"LEFT JOIN {qualified(parent.physical_name)} p ON c.{quote_ident(col)} = p.{quote_ident(pk)} "
            f"WHERE c.{quote_ident(col)} IS NOT NULL"
        )
    ).one()
    return int(row[0]), int(row[1])


def refresh_relationships(session: Session) -> list[TableRelationship]:
    """Recompute all relationships (cheap; run after any table is added, replaced or removed)."""
    session.execute(delete(TableRelationship))
    tables = list(session.scalars(select(DataTable).order_by(DataTable.name)))
    found: list[TableRelationship] = []
    for child in tables:
        child_cols = _columns(child)
        for parent in tables:
            if parent.id == child.id or parent.primary_key is None:
                continue
            parent_type = _columns(parent)[parent.primary_key]["type"]
            for col_name, col in child_cols.items():
                rule = _name_rule(col_name, parent)
                if rule is None or _TYPE_FAMILY.get(col["type"]) != _TYPE_FAMILY.get(parent_type):
                    continue
                distinct, matched = _match_stats(session, child, col_name, parent)
                if distinct == 0:
                    continue
                ratio = matched / distinct
                if ratio < MIN_MATCH_RATIO:
                    continue
                rel = TableRelationship(
                    child_table_id=child.id,
                    child_column=col_name,
                    parent_table_id=parent.id,
                    parent_column=parent.primary_key,
                    match_ratio=round(ratio, 6),
                    evidence={"name_rule": rule, "distinct_child_values": distinct, "matched": matched},
                )
                session.add(rel)
                found.append(rel)
    session.flush()
    return found
