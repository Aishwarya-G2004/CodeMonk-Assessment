"""Grounded, version-aware answers over uploaded documents.

retrieve (hybrid) -> resolve versions -> LLM answer with [E#] markers -> verify:
  * every marker must refer to a real evidence passage (unknown markers are removed);
  * a found answer must cite at least one passage;
  * every number in the answer must occur in the cited passages or their metadata (dates, versions),
    otherwise the model is asked once to correct it, and any remaining mismatch is reported.
Citations are built from the evidence metadata, never from model text, so file names, dates, pages
and sections in citations are always real.
"""

import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import DocumentChunk
from app.services.embeddings.service import get_embedding_service
from app.services.llm.client import LLMClient
from app.services.rag.prompts import build_doc_messages
from app.services.rag.retriever import retrieve
from app.services.versioning.resolver import EvidenceItem, EvidenceSet, build_evidence

log = logging.getLogger(__name__)

_MARKER = re.compile(r"\[(E\d+)\]")
_MARKER_GROUP = re.compile(r"\[(E\d+(?:\s*,\s*E\d+)*)\]")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


class DocReply(BaseModel):
    found: bool
    answer: str


@dataclass
class DocCitation:
    id: str
    chunk_id: uuid.UUID
    file_id: uuid.UUID
    filename: str
    title: str
    document_date: date | None
    date_label: str | None
    version_label: str | None
    section: str | None
    page: int | None
    quote: str
    version_status: str
    latest_filename: str | None = None  # set when this passage is from an older version
    latest_date: date | None = None


@dataclass
class DocAnswer:
    status: str  # found | not_found | no_documents
    question: str
    answer: str
    citations: list[DocCitation] = field(default_factory=list)
    evidence: EvidenceSet | None = None
    warnings: list[str] = field(default_factory=list)
    provider: str | None = None
    model: str | None = None
    elapsed_ms: int = 0


def normalize_markers(text: str) -> str:
    """[E1, E2] -> [E1][E2]"""
    return _MARKER_GROUP.sub(lambda m: "".join(f"[{p.strip()}]" for p in m.group(1).split(",")), text)


def cited_ids(text: str) -> list[str]:
    return list(dict.fromkeys(_MARKER.findall(text)))


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text)}


def ungrounded_numbers(answer: str, cited: list[EvidenceItem], question: str) -> set[str]:
    """Numbers in the answer that appear in none of the cited passages / their metadata / the question."""
    body = _MARKER.sub("", answer)
    allowed = _numbers(question)
    for item in cited:
        allowed |= _numbers(item.chunk.text) | _numbers(item.chunk.filename)
        for v in (item.version, item.latest):
            if v is None:
                continue
            if v.document_date:
                d = v.document_date
                allowed |= {str(d.year), str(d.month), str(d.day), f"{d.month:02d}", f"{d.day:02d}"}
            if v.version_label:
                allowed |= _numbers(v.version_label)
    return {n for n in _numbers(body) if n not in allowed}


_MONTHS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]


def mentions_date(text: str, d: date | None, *, year_is_unique: bool = True) -> bool:
    """Does the answer name this version's date? ISO ('2025-03-10'), '10 March 2025' and 'March 2025'
    always count; a bare year ('2025') counts only if no other version of the document shares it."""
    if d is None:
        return True
    low = text.lower().replace("‑", "-")
    month = _MONTHS[d.month - 1]
    named = (d.isoformat(), f"{d.day} {month} {d.year}", f"{month} {d.day}, {d.year}", f"{month} {d.year}")
    if any(form in low for form in named):
        return True
    return year_is_unique and str(d.year) in low


def older_versions_not_named(
    answer: str, cited: list[EvidenceItem], all_items: list[EvidenceItem] | None = None
) -> list[EvidenceItem]:
    """Cited passages from superseded / not-yet-effective versions whose date the answer never states."""
    pool = all_items or cited
    missing = []
    for item in cited:
        if item.version.status not in ("superseded", "not_yet_effective"):
            continue
        d = item.version.document_date
        siblings = {
            v.document_date
            for other in pool
            if other.family_key == item.family_key
            for v in (other.version, other.latest)
            if v is not None and v.document_date and v.document_date != d
        }
        unique_year = d is None or all(s.year != d.year for s in siblings)
        if not mentions_date(answer, d, year_is_unique=unique_year):
            missing.append(item)
    return missing


def version_note(item: EvidenceItem) -> str:
    v, latest = item.version, item.latest
    dated = f"{v.date_label or 'dated'} {v.document_date.isoformat()}" if v.document_date else "undated"
    note = f"_Note: this comes from an older version of the document, {v.filename} ({dated})"
    if latest is not None and latest.document_date:
        note += f"; the latest version is dated {latest.document_date.isoformat()} ({latest.filename})"
    return note + f". [{item.id}]_"


def to_citation(item: EvidenceItem) -> DocCitation:
    c, v = item.chunk, item.version
    quote = c.text if len(c.text) <= 600 else c.text[:597] + "..."
    return DocCitation(
        id=item.id,
        chunk_id=c.chunk_id,
        file_id=c.file_id,
        filename=c.filename,
        title=c.title,
        document_date=v.document_date,
        date_label=v.date_label,
        version_label=v.version_label,
        section=c.section,
        page=c.page,
        quote=quote,
        version_status=v.status,
        latest_filename=item.latest.filename if item.latest else None,
        latest_date=item.latest.document_date if item.latest else None,
    )


class DocumentAnswerer:
    def __init__(
        self, session: Session, llm: LLMClient | None = None, settings: Settings | None = None, embedder=None
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.llm = llm or LLMClient(self.settings)
        self.embedder = embedder or get_embedding_service()

    def gather_evidence(self, question: str) -> EvidenceSet:
        qvec = self.embedder.embed_query(question)
        retrieved = retrieve(self.session, question, qvec, self.settings.rag_top_k)
        return build_evidence(
            self.session,
            retrieved,
            qvec,
            question=question,
            chunks_per_version=self.settings.rag_chunks_per_version,
            max_families=self.settings.rag_max_families,
            full_document_max_chars=self.settings.rag_full_document_max_chars,
        )

    def answer(self, question: str, conversation_context: str | None = None) -> DocAnswer:
        started = time.monotonic()
        has_docs = self.session.scalar(select(func.count()).select_from(DocumentChunk))
        if not has_docs:
            return DocAnswer("no_documents", question, "No documents have been uploaded yet.")
        evidence = self.gather_evidence(question)
        if evidence.is_empty:
            return DocAnswer(
                "not_found", question, "I could not find this in the uploaded documents.", evidence=evidence
            )

        by_id = evidence.by_id()
        messages = build_doc_messages(question, evidence, conversation_context)
        result = DocAnswer("not_found", question, "", evidence=evidence)
        for attempt in (1, 2):
            reply, resp = self.llm.complete_json(messages, DocReply)
            result.provider, result.model = resp.provider, resp.model
            text = normalize_markers(reply.answer.strip())
            unknown = [i for i in cited_ids(text) if i not in by_id]
            for bad in unknown:  # never show a citation that points nowhere
                text = text.replace(f"[{bad}]", "")
            ids = [i for i in cited_ids(text) if i in by_id]
            problems: list[str] = []
            if reply.found and not ids:
                problems.append("The answer has no [E#] citation markers. Cite the passages for every fact.")
            loose = ungrounded_numbers(text, [by_id[i] for i in ids], question) if reply.found else set()
            if loose:
                problems.append(
                    f"These numbers are not in the passages you cited: {', '.join(sorted(loose))}. "
                    "Use only numbers written in the cited passages, and cite the passage that contains each."
                )
            unnamed = (
                older_versions_not_named(text, [by_id[i] for i in ids], evidence.items) if reply.found else []
            )
            if unnamed:
                names = "; ".join(
                    f"{i.version.filename} dated {i.version.document_date.isoformat()}"
                    for i in unnamed
                    if i.version.document_date
                )
                problems.append(
                    f"You used an older version ({names}) without saying so. State in the answer that this "
                    "comes from that dated version and that newer versions do not address it."
                )
            result.status = "found" if reply.found else "not_found"
            result.answer = text
            result.citations = [to_citation(by_id[i]) for i in ids]
            result.warnings = [f"unverified numbers: {', '.join(sorted(loose))}"] if loose else []
            if unnamed:
                result.warnings.append("older version used without naming its date")
            if unknown:
                result.warnings.append(f"removed citations to unknown passages: {', '.join(unknown)}")
            if not problems or attempt == 2:
                break
            log.info("Document answer failed checks (%s); asking for a correction", problems)
            messages = [
                *messages,
                {"role": "assistant", "content": reply.model_dump_json()},
                {
                    "role": "user",
                    "content": " ".join(problems) + " Reply with the corrected JSON object only.",
                },
            ]
        if result.status == "found" and not result.citations:
            result.status = "not_found"
            result.answer = "I could not find a properly supported answer in the uploaded documents."
        elif result.status == "found":
            # Guarantee the version disclosure: if the model still did not name an older version it relied
            # on, append a note built purely from citation metadata (no model text involved).
            cited = [by_id[c.id] for c in result.citations]
            for item in older_versions_not_named(result.answer, cited, evidence.items):
                result.answer += "\n\n" + version_note(item)
            result.warnings = [
                w for w in result.warnings if w != "older version used without naming its date"
            ]
        result.elapsed_ms = int((time.monotonic() - started) * 1000)
        return result
