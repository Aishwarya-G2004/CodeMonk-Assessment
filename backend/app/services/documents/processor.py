"""Extract -> metadata -> family -> chunks -> embeddings -> rows."""

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Document, DocumentChunk, File
from app.services.documents.chunker import build_chunks
from app.services.documents.extractors import extract
from app.services.documents.metadata import extract_metadata
from app.services.embeddings.service import chunk_embedding_text, get_embedding_service


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...


FAMILY_SIMILARITY = 0.8  # Jaccard overlap of title words to join an existing family


def _jaccard(a: str, b: str) -> float:
    sa, sb = set(a.split()), set(b.split())
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def resolve_family_key(session: Session, candidate: str) -> str:
    """Reuse an existing family whose title words nearly match (e.g. 'returns' vs 'return')."""
    existing = set(session.scalars(select(Document.family_key).distinct()))
    if candidate in existing:
        return candidate
    best = max(existing, key=lambda k: _jaccard(candidate, k), default=None)
    if best is not None and _jaccard(candidate, best) >= FAMILY_SIMILARITY:
        return best
    return candidate


def process_document(session: Session, file: File, data: bytes, embedder: Embedder | None = None) -> Document:
    extracted = extract(file.kind, data)
    meta = extract_metadata(extracted, file.original_filename)
    drafts = build_chunks(extracted.blocks, max_chars=get_settings().chunk_max_chars)

    document = Document(
        file_id=file.id,
        title=meta.title[:512],
        family_key=resolve_family_key(session, meta.family_key),
        document_date=meta.document_date,
        date_label=meta.date_label,
        date_source=meta.date_source,
        version_label=meta.version_label,
        supersedes=meta.supersedes,
        page_count=extracted.page_count,
        char_count=len(extracted.text),
        extra={
            **meta.notes,
            "block_count": len(extracted.blocks),
            "sections": [b.text for b in extracted.blocks if b.kind == "heading"],
        },
    )
    vectors = (embedder or get_embedding_service()).embed_documents(
        [chunk_embedding_text(meta.title, d.text) for d in drafts]
    )
    document.chunks = [
        DocumentChunk(
            chunk_index=i,
            text=d.text,
            page_number=d.page,
            section=(d.section or "")[:512] or None,
            char_start=d.char_start,
            char_end=d.char_end,
            embedding=vector,
        )
        for i, (d, vector) in enumerate(zip(drafts, vectors, strict=True))
    ]
    session.add(document)
    session.flush()
    return document
