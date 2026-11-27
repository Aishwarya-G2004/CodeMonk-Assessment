"""Text documents (PDF/DOCX/TXT), their version metadata, and searchable chunks."""

import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import get_settings
from app.db.base import Base
from app.models.mixins import CreatedAt, Timestamps, UUIDPrimaryKey

if TYPE_CHECKING:
    from app.models.file import File

EMBEDDING_DIM = get_settings().embedding_dim


class Document(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "documents"

    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    # Normalized key shared by all versions of the same document (e.g. "voltkart return refund policy").
    family_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    document_date: Mapped[date | None] = mapped_column(Date, index=True)
    date_label: Mapped[str | None] = mapped_column(String(64))  # "Document Date" / "Effective Date"
    date_source: Mapped[str | None] = mapped_column(String(16))  # "body" | "filename"
    version_label: Mapped[str | None] = mapped_column(String(64))  # e.g. "3.0", "2026.1"
    supersedes: Mapped[str | None] = mapped_column(String(64))
    page_count: Mapped[int | None] = mapped_column(Integer)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    file: Mapped["File"] = relationship(back_populates="document")
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DocumentChunk.chunk_index",
    )


class DocumentChunk(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
        Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_document_chunks_search_tsv", "search_tsv", postgresql_using="gin"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer)  # 1-based; None for TXT/DOCX
    section: Mapped[str | None] = mapped_column(String(512))  # nearest heading, e.g. "1. Return Window"
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    # Keyword search companion to vector search (exact terms such as "earbuds", "48 hours").
    search_tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', coalesce(section, '') || ' ' || text)", persisted=True),
    )

    document: Mapped["Document"] = relationship(back_populates="chunks")
