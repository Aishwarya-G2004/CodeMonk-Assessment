"""Hybrid retrieval over document chunks: pgvector cosine similarity + Postgres full-text search,
merged with reciprocal-rank fusion (RRF). Exact terms ("earbuds", "48 hours") are caught by the
keyword side even when the embedding similarity is only moderate, and vice versa.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk, File

RRF_K = 60
_WORD = re.compile(r"[a-z0-9]+")


@dataclass
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    file_id: uuid.UUID
    chunk_index: int
    text: str
    section: str | None
    page: int | None
    filename: str
    title: str
    family_key: str
    document_date: date | None
    date_label: str | None
    version_label: str | None
    similarity: float = 0.0  # cosine similarity to the query (1 = identical)
    keyword_rank: float = 0.0
    score: float = 0.0  # fused


def _base_query(*extra):
    return (
        select(DocumentChunk, Document, File, *extra)
        .join(Document, Document.id == DocumentChunk.document_id)
        .join(File, File.id == Document.file_id)
        .where(File.status == "ready")
    )


def _to_chunk(chunk: DocumentChunk, doc: Document, file: File) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk.id,
        document_id=doc.id,
        file_id=file.id,
        chunk_index=chunk.chunk_index,
        text=chunk.text,
        section=chunk.section,
        page=chunk.page_number,
        filename=file.original_filename,
        title=doc.title,
        family_key=doc.family_key,
        document_date=doc.document_date,
        date_label=doc.date_label,
        version_label=doc.version_label,
    )


def keyword_tsquery(question: str) -> str | None:
    words = [w for w in _WORD.findall(question.lower()) if len(w) > 2]
    return " | ".join(dict.fromkeys(words)) or None


def retrieve(session: Session, question: str, query_vector: list[float], top_k: int) -> list[RetrievedChunk]:
    pool: dict[uuid.UUID, RetrievedChunk] = {}
    candidates = top_k * 3

    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    vector_rows = session.execute(
        _base_query(distance.label("distance"))
        .where(DocumentChunk.embedding.is_not(None))
        .order_by(distance)
        .limit(candidates)
    ).all()
    for rank, (chunk, doc, file, dist) in enumerate(vector_rows, start=1):
        item = pool.setdefault(chunk.id, _to_chunk(chunk, doc, file))
        item.similarity = 1.0 - float(dist)
        item.score += 1.0 / (RRF_K + rank)

    if (tsq := keyword_tsquery(question)) is not None:
        query = func.to_tsquery("english", tsq)
        rank_expr = func.ts_rank_cd(DocumentChunk.search_tsv, query)
        kw_rows = session.execute(
            _base_query(rank_expr.label("rank"), distance.label("distance"))
            .where(DocumentChunk.search_tsv.op("@@")(query))
            .order_by(rank_expr.desc())
            .limit(candidates)
        ).all()
        for rank, (chunk, doc, file, kw_rank, dist) in enumerate(kw_rows, start=1):
            item = pool.setdefault(chunk.id, _to_chunk(chunk, doc, file))
            item.keyword_rank = float(kw_rank)
            if dist is not None:
                item.similarity = 1.0 - float(dist)
            item.score += 1.0 / (RRF_K + rank)

    return sorted(pool.values(), key=lambda c: c.score, reverse=True)[:top_k]


def all_chunks_in_document(
    session: Session, document_id: uuid.UUID, query_vector: list[float]
) -> list[RetrievedChunk]:
    """Every chunk of a document in reading order, with its similarity to the query."""
    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    rows = session.execute(
        _base_query(distance.label("distance"))
        .where(Document.id == document_id)
        .order_by(DocumentChunk.chunk_index)
    ).all()
    out = []
    for chunk, doc, file, dist in rows:
        item = _to_chunk(chunk, doc, file)
        item.similarity = 1.0 - float(dist) if dist is not None else 0.0
        out.append(item)
    return out


def keyword_chunks_in_document(
    session: Session, document_id: uuid.UUID, question: str, query_vector: list[float], limit: int
) -> list[RetrievedChunk]:
    """Chunks of one document matching the question's words (catches exact terms embeddings miss)."""
    tsq = keyword_tsquery(question)
    if tsq is None:
        return []
    query = func.to_tsquery("english", tsq)
    rank_expr = func.ts_rank_cd(DocumentChunk.search_tsv, query)
    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    rows = session.execute(
        _base_query(distance.label("distance"))
        .where(Document.id == document_id, DocumentChunk.search_tsv.op("@@")(query))
        .order_by(rank_expr.desc())
        .limit(limit)
    ).all()
    out = []
    for chunk, doc, file, dist in rows:
        item = _to_chunk(chunk, doc, file)
        item.similarity = 1.0 - float(dist) if dist is not None else 0.0
        out.append(item)
    return out


def best_chunks_in_document(
    session: Session, document_id: uuid.UUID, query_vector: list[float], limit: int
) -> list[RetrievedChunk]:
    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    rows = session.execute(
        _base_query(distance.label("distance"))
        .where(Document.id == document_id, DocumentChunk.embedding.is_not(None))
        .order_by(distance)
        .limit(limit)
    ).all()
    out = []
    for chunk, doc, file, dist in rows:
        item = _to_chunk(chunk, doc, file)
        item.similarity = 1.0 - float(dist)
        out.append(item)
    return out
