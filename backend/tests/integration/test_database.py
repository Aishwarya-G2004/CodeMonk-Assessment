"""Phase 2: schema, constraints, pgvector and persistence against a real PostgreSQL."""

import hashlib
import uuid
from datetime import date

import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import ChatMessage, ChatSession, Document, DocumentChunk, File

pytestmark = pytest.mark.db


def _file(name: str = "a.pdf", content: bytes = b"x", kind: str = "pdf") -> File:
    return File(
        original_filename=name,
        kind=kind,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        storage_key=f"test/{uuid.uuid4()}",
    )


def test_migration_creates_schema(test_database_url):
    engine = create_engine(test_database_url)
    try:
        insp = inspect(engine)
        tables = set(insp.get_table_names())
        assert {
            "files",
            "data_tables",
            "table_relationships",
            "documents",
            "document_chunks",
            "chat_sessions",
            "chat_messages",
            "alembic_version",
        } <= tables
        assert get_settings().uploaded_tables_schema in insp.get_schema_names()
        index_names = {ix["name"] for ix in insp.get_indexes("document_chunks")}
        assert "ix_document_chunks_embedding_hnsw" in index_names
        assert "ix_document_chunks_search_tsv" in index_names
        with engine.connect() as conn:
            assert conn.execute(text("SELECT extversion FROM pg_extension WHERE extname='vector'")).scalar()
            dim = conn.execute(
                text(
                    "SELECT atttypmod FROM pg_attribute WHERE attrelid = 'document_chunks'::regclass "
                    "AND attname = 'embedding'"
                )
            ).scalar()
            assert dim == get_settings().embedding_dim
    finally:
        engine.dispose()


def test_chat_history_survives_engine_restart(db_session: Session, test_database_url):
    chat = ChatSession(title="Chat 1")
    db_session.add(chat)
    db_session.flush()
    for i, role in enumerate(["user", "assistant", "user"]):
        db_session.add(
            ChatMessage(
                session_id=chat.id,
                role=role,
                content=f"m{i}",
                citations=[{"id": "c1", "type": "table"}] if role == "assistant" else [],
            )
        )
        db_session.flush()  # distinct created_at ordering within the transaction
    db_session.commit()
    chat_id = chat.id

    # Simulate a backend restart: brand-new engine and session, nothing cached in Python.
    fresh = create_engine(test_database_url)
    try:
        with Session(fresh) as s:
            restored = s.get(ChatSession, chat_id)
            assert restored is not None and restored.title == "Chat 1"
            assert [m.content for m in restored.messages] == ["m0", "m1", "m2"]
            assert restored.messages[1].citations == [{"id": "c1", "type": "table"}]
    finally:
        fresh.dispose()


def test_duplicate_file_content_rejected(db_session: Session):
    db_session.add(_file("a.pdf", b"same"))
    db_session.commit()
    db_session.add(_file("renamed.pdf", b"same"))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_check_constraints(db_session: Session):
    chat = ChatSession()
    db_session.add(chat)
    db_session.flush()
    db_session.add(ChatMessage(session_id=chat.id, role="system", content="x"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_vector_search_and_keyword_index(db_session: Session):
    dim = get_settings().embedding_dim
    f = _file()
    doc = Document(file=f, title="Policy", family_key="policy", document_date=date(2025, 9, 1))

    def vec(hot: int) -> list[float]:
        v = [0.0] * dim
        v[hot] = 1.0
        return v

    doc.chunks = [
        DocumentChunk(
            chunk_index=0, text="Gold members: 30 days", section="1. Return Window", embedding=vec(0)
        ),
        DocumentChunk(chunk_index=1, text="Opened earbuds are not returnable", section="5", embedding=vec(1)),
    ]
    db_session.add(doc)
    db_session.commit()

    nearest = db_session.scalars(
        select(DocumentChunk).order_by(DocumentChunk.embedding.cosine_distance(vec(1))).limit(1)
    ).one()
    assert nearest.chunk_index == 1

    hits = db_session.scalars(
        select(DocumentChunk.chunk_index).where(
            DocumentChunk.search_tsv.op("@@")(func.plainto_tsquery("english", "earbuds"))
        )
    ).all()
    assert hits == [1]
    # The heading is searchable too (tsvector includes the section).
    window = func.plainto_tsquery("english", "window")
    assert db_session.scalar(select(func.count()).where(DocumentChunk.search_tsv.op("@@")(window))) == 1


def test_deleting_file_cascades_to_document_and_chunks(db_session: Session):
    f = _file()
    doc = Document(file=f, title="T", family_key="t")
    doc.chunks = [DocumentChunk(chunk_index=0, text="hello")]
    db_session.add(doc)
    db_session.commit()

    db_session.delete(db_session.get(File, f.id))
    db_session.commit()
    assert db_session.scalar(select(func.count()).select_from(Document)) == 0
    assert db_session.scalar(select(func.count()).select_from(DocumentChunk)) == 0
