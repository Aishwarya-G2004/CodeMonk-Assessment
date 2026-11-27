"""Document version resolution.

For every document family that the retrieval touched, gather evidence from *all* its versions:
the best-matching sections of each version, labelled newest-first as LATEST / SUPERSEDED (or
NOT YET EFFECTIVE when dated in the future, UNDATED when no date was found).

Why not just keep the newest version? Newer versions often *omit* topics (the 2025-09 return
policy has no damaged-on-delivery section). Showing the newest version's closest sections next to
the older version's matching section lets the answer say "only the 2024-04-01 version states this;
the newer versions do not address it" instead of inventing a reversal or hiding the fact.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, File
from app.services.rag.retriever import (
    RetrievedChunk,
    all_chunks_in_document,
    best_chunks_in_document,
    keyword_chunks_in_document,
)

FAMILY_RELEVANCE_MARGIN = 0.12  # cosine-similarity gap from the best family

VersionStatus = Literal["latest", "superseded", "not_yet_effective", "undated", "only_version"]


@dataclass
class VersionInfo:
    document_id: uuid.UUID
    filename: str
    title: str
    document_date: date | None
    date_label: str | None
    version_label: str | None
    status: VersionStatus
    complete: bool = False  # True when every section of this version is in the evidence

    def label(self) -> str:
        parts = [self.filename]
        if self.document_date:
            parts.append(f"{self.date_label or 'dated'} {self.document_date.isoformat()}")
        if self.version_label:
            parts.append(f"version {self.version_label}")
        return ", ".join(parts)


@dataclass
class EvidenceItem:
    id: str  # "E1", "E2", ... (what the answer cites)
    chunk: RetrievedChunk
    version: VersionInfo
    family_key: str
    latest: VersionInfo | None  # the family's current version (None if this is it)


@dataclass
class FamilyEvidence:
    family_key: str
    title: str
    versions: list[VersionInfo]  # newest first
    items: list[EvidenceItem] = field(default_factory=list)


@dataclass
class EvidenceSet:
    families: list[FamilyEvidence]

    @property
    def items(self) -> list[EvidenceItem]:
        return [i for f in self.families for i in f.items]

    def by_id(self) -> dict[str, EvidenceItem]:
        return {i.id: i for i in self.items}

    @property
    def is_empty(self) -> bool:
        return not self.items


def classify_versions(docs: list[tuple[Document, File]], today: date) -> list[VersionInfo]:
    """Newest first; the newest document dated on or before `today` is the latest."""
    ordered = sorted(
        docs,
        key=lambda df: (df[0].document_date is not None, df[0].document_date or date.min, df[0].created_at),
        reverse=True,
    )
    infos: list[VersionInfo] = []
    latest_assigned = False
    for doc, file in ordered:
        if len(ordered) == 1:
            status: VersionStatus = "only_version"
        elif doc.document_date is None:
            status = "undated"
        elif doc.document_date > today:
            status = "not_yet_effective"
        elif not latest_assigned:
            status, latest_assigned = "latest", True
        else:
            status = "superseded"
        infos.append(
            VersionInfo(
                doc.id,
                file.original_filename,
                doc.title,
                doc.document_date,
                doc.date_label,
                doc.version_label,
                status,
            )
        )
    return infos


def build_evidence(
    session: Session,
    retrieved: list[RetrievedChunk],
    query_vector: list[float],
    *,
    question: str,
    chunks_per_version: int,
    max_families: int,
    full_document_max_chars: int,
    today: date | None = None,
) -> EvidenceSet:
    today = today or date.today()
    best_by_family: dict[str, float] = {}
    for c in retrieved:  # retrieval order = relevance order
        best_by_family[c.family_key] = max(best_by_family.get(c.family_key, -1.0), c.similarity)
    top = max(best_by_family.values(), default=0.0)
    # Keep families that are nearly as relevant as the best one (drops tangential documents).
    family_order = [k for k, s in best_by_family.items() if s >= top - FAMILY_RELEVANCE_MARGIN][:max_families]

    families: list[FamilyEvidence] = []
    counter = 0
    for key in family_order:
        docs = session.execute(
            select(Document, File)
            .join(File, File.id == Document.file_id)
            .where(Document.family_key == key, File.status == "ready")
        ).all()
        versions = classify_versions([(d, f) for d, f in docs], today)
        current = next((v for v in versions if v.status in ("latest", "only_version")), None)
        fam = FamilyEvidence(family_key=key, title=versions[0].title if versions else key, versions=versions)

        sizes = {d.id: d.char_count for d, _ in docs}
        for version in versions:
            if sizes.get(version.document_id, 0) <= full_document_max_chars:
                # Short version: include all of it (reading order), so absence of a topic is visible.
                ordered = all_chunks_in_document(session, version.document_id, query_vector)
                version.complete = True
            else:
                # Long version: best sections by meaning + sections containing the question's words
                # + anything the global retrieval already picked from it.
                chosen = {
                    c.chunk_id: c
                    for c in best_chunks_in_document(
                        session, version.document_id, query_vector, chunks_per_version
                    )
                }
                for c in keyword_chunks_in_document(session, version.document_id, question, query_vector, 2):
                    chosen.setdefault(c.chunk_id, c)
                for c in retrieved:
                    if c.document_id == version.document_id:
                        chosen.setdefault(c.chunk_id, c)
                ordered = sorted(chosen.values(), key=lambda c: c.similarity, reverse=True)
            for chunk in ordered:
                counter += 1
                fam.items.append(
                    EvidenceItem(
                        id=f"E{counter}",
                        chunk=chunk,
                        version=version,
                        family_key=key,
                        latest=None if version is current else current,
                    )
                )
        families.append(fam)
    return EvidenceSet(families=families)
