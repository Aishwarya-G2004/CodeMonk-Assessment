"""Initial schema: files, CSV table catalog, documents + vector chunks, chat memory.

Revision ID: 0001
Revises:
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.config import get_settings

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_settings = get_settings()
EMBEDDING_DIM = _settings.embedding_dim
UPLOADED_SCHEMA = _settings.uploaded_tables_schema


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{UPLOADED_SCHEMA}"')

    op.create_table(
        "files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("content_type", sa.String(128)),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("kind IN ('csv', 'pdf', 'docx', 'txt')", name=op.f("ck_files_kind_valid")),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'failed')", name=op.f("ck_files_status_valid")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_files")),
        sa.UniqueConstraint("sha256", name=op.f("uq_files_sha256")),
    )

    op.create_table(
        "data_tables",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(63), nullable=False),
        sa.Column("physical_name", sa.String(63), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("columns", postgresql.JSONB(), nullable=False),
        sa.Column("primary_key", sa.String(63)),
        _ts("created_at"),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(
            ["file_id"], ["files.id"], name=op.f("fk_data_tables_file_id_files"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_tables")),
        sa.UniqueConstraint("file_id", name=op.f("uq_data_tables_file_id")),
        sa.UniqueConstraint("name", name=op.f("uq_data_tables_name")),
        sa.UniqueConstraint("physical_name", name=op.f("uq_data_tables_physical_name")),
    )

    op.create_table(
        "table_relationships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("child_table_id", sa.Uuid(), nullable=False),
        sa.Column("child_column", sa.String(63), nullable=False),
        sa.Column("parent_table_id", sa.Uuid(), nullable=False),
        sa.Column("parent_column", sa.String(63), nullable=False),
        sa.Column("match_ratio", sa.Float(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(
            ["child_table_id"],
            ["data_tables.id"],
            name=op.f("fk_table_relationships_child_table_id_data_tables"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_table_id"],
            ["data_tables.id"],
            name=op.f("fk_table_relationships_parent_table_id_data_tables"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_table_relationships")),
        sa.UniqueConstraint(
            "child_table_id", "child_column", "parent_table_id", "parent_column", name="uq_table_relationship"
        ),
    )
    op.create_index(op.f("ix_table_relationships_child_table_id"), "table_relationships", ["child_table_id"])
    op.create_index(
        op.f("ix_table_relationships_parent_table_id"), "table_relationships", ["parent_table_id"]
    )

    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("family_key", sa.String(255), nullable=False),
        sa.Column("document_date", sa.Date()),
        sa.Column("date_label", sa.String(64)),
        sa.Column("date_source", sa.String(16)),
        sa.Column("version_label", sa.String(64)),
        sa.Column("supersedes", sa.String(64)),
        sa.Column("page_count", sa.Integer()),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("extra", postgresql.JSONB(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(
            ["file_id"], ["files.id"], name=op.f("fk_documents_file_id_files"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
        sa.UniqueConstraint("file_id", name=op.f("uq_documents_file_id")),
    )
    op.create_index(op.f("ix_documents_family_key"), "documents", ["family_key"])
    op.create_index(op.f("ix_documents_document_date"), "documents", ["document_date"])

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("page_number", sa.Integer()),
        sa.Column("section", sa.String(512)),
        sa.Column("char_start", sa.Integer()),
        sa.Column("char_end", sa.Integer()),
        sa.Column("embedding", Vector(EMBEDDING_DIM)),
        sa.Column(
            "search_tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', coalesce(section, '') || ' ' || text)", persisted=True),
        ),
        _ts("created_at"),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_chunks_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_chunks")),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
    )
    op.create_index(op.f("ix_document_chunks_document_id"), "document_chunks", ["document_id"])
    op.create_index(
        "ix_document_chunks_embedding_hnsw",
        "document_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index(
        "ix_document_chunks_search_tsv", "document_chunks", ["search_tsv"], postgresql_using="gin"
    )

    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_sessions")),
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("web_search_enabled", sa.Boolean(), nullable=False),
        sa.Column("route", sa.String(32)),
        sa.Column("citations", postgresql.JSONB(), nullable=False),
        sa.Column("chart", postgresql.JSONB()),
        sa.Column("extra", postgresql.JSONB(), nullable=False),
        _ts("created_at"),
        sa.CheckConstraint("role IN ('user', 'assistant')", name=op.f("ck_chat_messages_role_valid")),
        sa.CheckConstraint("status IN ('complete', 'error')", name=op.f("ck_chat_messages_status_valid")),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["chat_sessions.id"],
            name=op.f("fk_chat_messages_session_id_chat_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
    )
    op.create_index("ix_chat_messages_session_created", "chat_messages", ["session_id", "created_at"])


def downgrade() -> None:
    for table in (
        "chat_messages",
        "chat_sessions",
        "document_chunks",
        "documents",
        "table_relationships",
        "data_tables",
        "files",
    ):
        op.drop_table(table)
    # CSV-derived tables live only in this schema; dropping it removes them with their catalog.
    op.execute(f'DROP SCHEMA IF EXISTS "{UPLOADED_SCHEMA}" CASCADE')
    # The vector extension is left installed (harmless; may be shared with other schemas).
