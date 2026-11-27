"""Find business definitions in uploaded documents that apply to a table question.

Example: "Revenue = sum of line amounts for orders with order_status = Delivered" lives in the
uploaded data dictionary, not in the CSVs. Without it a model must guess whether cancelled orders
count. This module finds such passages generically: keyword search over document chunks, keeping
only chunks that talk about the loaded tables (they mention their table/column names).
The passages are passed to the SQL generator and cited in the answer.
"""

import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.sql_engine.catalog import Catalog

_WORD = re.compile(r"[a-z0-9]+")
_STOP = {
    "what",
    "which",
    "who",
    "how",
    "many",
    "much",
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "show",
    "give",
    "list",
    "were",
    "was",
    "are",
    "is",
    "did",
    "does",
    "in",
    "of",
    "by",
    "a",
    "an",
    "to",
}


@dataclass
class RuleSnippet:
    chunk_id: str
    text: str
    filename: str
    section: str | None
    page: int | None
    document_date: date | None


def _mentions(chunk_text: str, identifiers: set[str]) -> tuple[int, int]:
    """(# distinct snake_case identifiers mentioned, # plain identifiers mentioned)."""
    low = chunk_text.lower()
    found = {i for i in identifiers if re.search(rf"(?<![a-z0-9_]){re.escape(i)}(?![a-z0-9_])", low)}
    return sum("_" in i for i in found), sum("_" not in i for i in found)


def find_business_rules(
    session: Session, question: str, catalog: Catalog, limit: int = 3
) -> list[RuleSnippet]:
    if catalog.is_empty:
        return []
    terms = [w for w in _WORD.findall(question.lower()) if w not in _STOP and len(w) > 2]
    if not terms:
        return []
    tsquery = " | ".join(dict.fromkeys(terms))  # OR of the question's words
    rows = session.execute(
        text("""
            SELECT c.id, c.text, c.section, c.page_number, f.original_filename, d.document_date,
                   ts_rank(c.search_tsv, q) AS rank
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            JOIN files f ON f.id = d.file_id, to_tsquery('english', :q) q
            WHERE c.search_tsv @@ q AND f.status = 'ready'
            ORDER BY rank DESC
            LIMIT 25
        """),
        {"q": tsquery},
    ).all()

    identifiers = catalog.identifiers()
    picked: list[RuleSnippet] = []
    for row in rows:
        snake, plain = _mentions(row.text, identifiers)
        # Data documentation names columns like order_status; ordinary prose rarely does.
        if snake >= 1 or plain >= 4:
            picked.append(
                RuleSnippet(
                    str(row.id),
                    row.text,
                    row.original_filename,
                    row.section,
                    row.page_number,
                    row.document_date,
                )
            )
        if len(picked) == limit:
            break
    return picked
