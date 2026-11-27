"""Compose a cited answer from mixed evidence: SQL results [T#], document passages [E#], web results [W#].

Used for the sql, hybrid, web and conversation routes (document-only questions use DocumentAnswerer).
Verification mirrors the document answerer: unknown markers are dropped, a factual answer must cite,
every number must appear in the cited evidence (SQL cells, passages, snippets) or the question, and an
older document version that was used must be named by its date (else a metadata note is appended).
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import date as _date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel

from app.services.citations.builder import WebResult, json_value
from app.services.hybrid.prompts import COMPOSER_SYSTEM_PROMPT, CONVERSATION_SYSTEM_PROMPT
from app.services.llm.client import LLMClient, ModelRole
from app.services.rag.answerer import (
    normalize_markers,
    older_versions_not_named,
    version_note,
)
from app.services.rag.prompts import render_evidence
from app.services.sql_engine.engine import SqlAnswer
from app.services.versioning.resolver import EvidenceItem, EvidenceSet

log = logging.getLogger(__name__)

_MARKER = re.compile(r"\[([TEW]\d+)\]")
_MARKER_GROUP = re.compile(r"\[([TEW]\d+(?:\s*,\s*[TEW]\d+)+)\]")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


class ComposerReply(BaseModel):
    answer: str


@dataclass
class ComposedAnswer:
    answer: str
    used_ids: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    provider: str | None = None
    model: str | None = None


def render_sql(cid: str, ans: SqlAnswer, max_rows: int = 40) -> str:
    lines = [
        f"[{cid}] SQL result over tables {', '.join(ans.tables)} - {ans.row_count} row(s)"
        f"{' (truncated)' if ans.truncated else ''}"
    ]
    if ans.explanation:
        lines.append(f"What it computes: {ans.explanation}")
    if ans.assumptions:
        lines.append("Assumptions: " + "; ".join(ans.assumptions))
    for r in ans.rules:
        lines.append(f"Business rule applied (from {r.filename}): {' '.join(r.text.split())[:300]}")
    lines.append(" | ".join(ans.columns))
    for row in ans.rows[:max_rows]:
        lines.append(" | ".join(str(json_value(v)) for v in row))
    if ans.row_count > max_rows:
        lines.append(f"... {ans.row_count - max_rows} more rows")
    return "\n".join(lines)


def render_web(results: list[tuple[str, WebResult]]) -> str:
    return "\n\n".join(f"[{cid}] {r.title} - {r.url}\n{r.content[:1200]}" for cid, r in results)


def _num_forms(value: Any) -> set[str]:
    """Textual forms of one evidence value that an answer may legitimately contain."""
    forms = {n.replace(",", "") for n in _NUMBER.findall(str(json_value(value)))}
    try:
        d = Decimal(str(json_value(value)))
        forms |= {format(d.quantize(Decimal("0.01")), "f"), format(d.quantize(Decimal("1")), "f")}
    except (InvalidOperation, ValueError):
        pass
    return forms


def _answer_numbers(text: str) -> set[str]:
    body = _MARKER.sub("", text)
    out = set()
    for n in _NUMBER.findall(body):
        n = n.replace(",", "")
        out.add(n.rstrip("0").rstrip(".") if "." in n else n)
    return out


def ungrounded(
    answer: str, *, question: str, sql: list[SqlAnswer], docs: list[EvidenceItem], web: list[WebResult]
) -> set[str]:
    allowed: set[str] = {n.replace(",", "") for n in _NUMBER.findall(question)}
    for a in sql:
        # Counts of result rows ("top 3", "2 customers"); 0 only if the result really is empty.
        allowed |= {str(i) for i in range(1 if a.row_count else 0, a.row_count + 1)}
        for row in a.rows:
            for v in row:
                allowed |= _num_forms(v)
        for text in [a.explanation, *a.assumptions, *(r.text for r in a.rules)]:
            allowed |= {n.replace(",", "") for n in _NUMBER.findall(text or "")}
    for item in docs:
        allowed |= {n.replace(",", "") for n in _NUMBER.findall(item.chunk.text + " " + item.chunk.filename)}
        for v in (item.version, item.latest):
            if v is not None and v.document_date:
                d = v.document_date
                allowed |= {str(d.year), str(d.month), str(d.day), f"{d.month:02d}", f"{d.day:02d}"}
            if v is not None and v.version_label:
                allowed |= {n for n in _NUMBER.findall(v.version_label)}
    for w in web:
        allowed |= {n.replace(",", "") for n in _NUMBER.findall(w.title + " " + w.content)}
    allowed = {a.rstrip("0").rstrip(".") if "." in a else a for a in allowed}
    return {n for n in _answer_numbers(answer) if n not in allowed}


def compose(
    llm: LLMClient,
    question: str,
    *,
    sql: dict[str, SqlAnswer] | None = None,
    docs: EvidenceSet | None = None,
    web: list[tuple[str, WebResult]] | None = None,
    conversation: str | None = None,
    role: ModelRole = "main",
) -> ComposedAnswer:
    sql = sql or {}
    web = web or []
    doc_items = {i.id: i for i in docs.items} if docs else {}
    parts = [render_sql(cid, a) for cid, a in sql.items()]
    if docs and not docs.is_empty:
        parts.append(render_evidence(docs))
    if web:
        parts.append(render_web(web))
    user = ["EVIDENCE\n\n" + "\n\n".join(parts)] if parts else ["EVIDENCE: (none)"]
    if conversation:
        user.append(f"EARLIER IN THIS CONVERSATION (for resolving references only):\n{conversation}")
    user.append(f"TODAY'S DATE: {_date.today().isoformat()}")
    user.append(f"QUESTION: {question}")
    messages = [
        {"role": "system", "content": COMPOSER_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user)},
    ]

    valid = set(sql) | set(doc_items) | {cid for cid, _ in web}
    result = ComposedAnswer(answer="")
    for attempt in (1, 2):
        reply, resp = llm.complete_json(messages, ComposerReply, role=role)
        result.provider, result.model = resp.provider, resp.model
        text = _MARKER_GROUP.sub(
            lambda m: "".join(f"[{p.strip()}]" for p in m.group(1).split(",")),
            normalize_markers(reply.answer.strip()),
        )
        unknown = [i for i in dict.fromkeys(_MARKER.findall(text)) if i not in valid]
        for bad in unknown:
            text = text.replace(f"[{bad}]", "")
        used = [i for i in dict.fromkeys(_MARKER.findall(text)) if i in valid]
        loose = ungrounded(
            text,
            question=question,
            sql=[sql[i] for i in used if i in sql],
            docs=[doc_items[i] for i in used if i in doc_items],
            web=[r for cid, r in web if cid in used],
        )
        problems = []
        if valid and not used:
            problems.append("The answer cites no evidence. Add [T#]/[E#]/[W#] markers for every fact.")
        if loose:
            problems.append(
                f"These numbers are not in the evidence you cited: {', '.join(sorted(loose))}. "
                "Copy numbers exactly from the evidence (no rounding or unit conversion) and cite it."
            )
        unnamed = older_versions_not_named(
            text, [doc_items[i] for i in used if i in doc_items], list(doc_items.values())
        )
        if unnamed:
            problems.append(
                "You used an older document version without naming its date; say which dated "
                "version it comes from."
            )
        result.answer, result.used_ids = text, used
        result.warnings = [f"unverified numbers: {', '.join(sorted(loose))}"] if loose else []
        if unknown:
            result.warnings.append(f"removed citations to unknown evidence: {', '.join(unknown)}")
        if not problems or attempt == 2:
            break
        log.info("Composed answer failed checks (%s); asking for a correction", problems)
        messages = [
            *messages,
            {"role": "assistant", "content": reply.model_dump_json()},
            {"role": "user", "content": " ".join(problems) + " Reply with the corrected JSON only."},
        ]

    for item in older_versions_not_named(
        result.answer, [doc_items[i] for i in result.used_ids if i in doc_items], list(doc_items.values())
    ):
        result.answer += "\n\n" + version_note(item)
    return result


def summarize_conversation(llm: LLMClient, question: str, transcript: str) -> ComposedAnswer:
    messages = [
        {"role": "system", "content": CONVERSATION_SYSTEM_PROMPT},
        {"role": "user", "content": f"TRANSCRIPT:\n{transcript or '(empty)'}\n\nQUESTION: {question}"},
    ]
    reply, resp = llm.complete_json(messages, ComposerReply, role="main")
    return ComposedAnswer(answer=reply.answer.strip(), provider=resp.provider, model=resp.model)
