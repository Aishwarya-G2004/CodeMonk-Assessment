"""Prompts for grounded document answers with version awareness. Generic: no sample-specific text."""

from app.services.versioning.resolver import EvidenceSet

STATUS_TEXT = {
    "latest": "LATEST version",
    "only_version": "only version",
    "superseded": "SUPERSEDED (older version)",
    "not_yet_effective": "NOT YET EFFECTIVE (dated in the future)",
    "undated": "UNDATED",
}

DOC_SYSTEM_PROMPT = """Answer using ONLY the evidence passages below from the user's uploaded documents. Each passage states its document version.

Citations: Put [E#] after each sentence that uses a passage. Cite only passages that contain the fact. No marker for absences — name the version by date instead.

Versions:
1. Conflicting values across versions → use the LATEST value. You may note older values with their date.
2. Fact only in an older version, newer versions silent on it → answer from the older version, name its date, say newer versions do not address it. Do not say it was reversed.
3. Question about a past date → use the version in effect then.
4. NOT YET EFFECTIVE version → only applies from its date; say so.

If passages do not contain the answer, set "found": false. Never use outside knowledge.
Start with the direct answer, then version notes. Be concise.

Reply JSON only: {"found": true, "answer": "markdown with [E#] markers"}"""


def render_evidence(evidence: EvidenceSet) -> str:
    blocks: list[str] = []
    for fam in evidence.families:
        summary = "; ".join(
            f"{v.document_date.isoformat() if v.document_date else 'undated'}"
            f"{f' (v{v.version_label})' if v.version_label else ''} = {STATUS_TEXT[v.status]} [{v.filename}]"
            f"{' (complete text shown)' if v.complete else ' (excerpts only)'}"
            for v in fam.versions
        )
        blocks.append(f'=== DOCUMENT FAMILY: "{fam.title}" - versions newest first: {summary}')
        for item in fam.items:
            v, c = item.version, item.chunk
            where = [f"section: {c.section}" if c.section else None, f"page {c.page}" if c.page else None]
            header = (
                f"[{item.id}] {v.filename} | {v.date_label or 'date'}: "
                f"{v.document_date.isoformat() if v.document_date else 'unknown'}"
                f"{f' | version {v.version_label}' if v.version_label else ''} | {STATUS_TEXT[v.status]}"
                f" | {' | '.join(w for w in where if w)}"
            )
            blocks.append(f"{header}\n{c.text}")
    return "\n\n".join(blocks)


def build_doc_messages(question: str, evidence: EvidenceSet, conversation_context: str | None) -> list[dict]:
    user = [f"EVIDENCE\n\n{render_evidence(evidence)}"]
    if conversation_context:
        user.append(f"EARLIER IN THIS CONVERSATION (for resolving references only):\n{conversation_context}")
    user.append(f"QUESTION: {question}")
    return [{"role": "system", "content": DOC_SYSTEM_PROMPT}, {"role": "user", "content": "\n\n".join(user)}]
