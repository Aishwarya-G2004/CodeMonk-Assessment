"""Catalog of tables created from uploaded CSVs, and the relationships inferred between them.

The rows themselves live in real typed tables in the `uploaded_data` schema (physical_name);
these catalog rows describe them for the SQL generator and for citations.
"""

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import Timestamps, UUIDPrimaryKey

if TYPE_CHECKING:
    from app.models.file import File


class DataTable(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "data_tables"

    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    # Logical name shown to users/LLM (from the file name, e.g. "orders").
    name: Mapped[str] = mapped_column(String(63), nullable=False, unique=True)
    # Postgres identifier inside the uploaded-data schema.
    physical_name: Mapped[str] = mapped_column(String(63), nullable=False, unique=True)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # [{name, sql_type, nullable, unique, distinct_count, sample_values}, ...]
    columns: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    primary_key: Mapped[str | None] = mapped_column(String(63))

    file: Mapped["File"] = relationship(back_populates="data_table")


class TableRelationship(UUIDPrimaryKey, Timestamps, Base):
    """Inferred foreign key: child.child_column -> parent.parent_column."""

    __tablename__ = "table_relationships"
    __table_args__ = (
        UniqueConstraint(
            "child_table_id", "child_column", "parent_table_id", "parent_column", name="uq_table_relationship"
        ),
    )

    child_table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_tables.id", ondelete="CASCADE"), nullable=False, index=True
    )
    child_column: Mapped[str] = mapped_column(String(63), nullable=False)
    parent_table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_tables.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_column: Mapped[str] = mapped_column(String(63), nullable=False)
    # Share of non-null child values found in the parent key (1.0 = full referential integrity).
    match_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
