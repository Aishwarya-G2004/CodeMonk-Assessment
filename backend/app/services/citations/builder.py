"""One JSON-serializable citation format for tables, documents and web results.

Citations are built only from data the system actually retrieved or executed (SQL text, result rows,
chunk metadata, search results) - never from model output - and are stored with each assistant message,
so the UI and the PDF export show exactly what supported the answer.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.services.rag.answerer import DocCitation
from app.services.sql_engine.engine import SqlAnswer

PREVIEW_ROWS = 25


def json_value(v: Any) -> Any:
    """Exact, JSON-safe cell values: Decimals as plain strings (no float rounding), dates as ISO."""
    if isinstance(v, Decimal):
        text = format(v.normalize(), "f")
        return text if "." not in text else text.rstrip("0").rstrip(".") or "0"
    if isinstance(v, date):
        return v.isoformat()
    return v


def table_citation(cid: str, ans: SqlAnswer) -> dict[str, Any]:
    return {
        "id": cid,
        "type": "table",
        "tables": ans.tables,
        "sql": ans.sql,
        "explanation": ans.explanation,
        "assumptions": ans.assumptions,
        "columns": ans.columns,
        "rows": [[json_value(v) for v in r] for r in ans.rows[:PREVIEW_ROWS]],
        "row_count": ans.row_count,
        "truncated": ans.truncated or ans.row_count > PREVIEW_ROWS,
        "business_rules": [
            {
                "filename": r.filename,
                "section": r.section,
                "page": r.page,
                "document_date": r.document_date.isoformat() if r.document_date else None,
                "text": r.text[:600],
            }
            for r in ans.rules
        ],
    }


def document_citation(c: DocCitation) -> dict[str, Any]:
    return {
        "id": c.id,
        "type": "document",
        "file_id": str(c.file_id),
        "filename": c.filename,
        "title": c.title,
        "document_date": c.document_date.isoformat() if c.document_date else None,
        "date_label": c.date_label,
        "version_label": c.version_label,
        "section": c.section,
        "page": c.page,
        "quote": c.quote,
        "version_status": c.version_status,
        "latest_filename": c.latest_filename,
        "latest_date": c.latest_date.isoformat() if c.latest_date else None,
    }


@dataclass
class WebResult:
    title: str
    url: str
    content: str


def web_citation(cid: str, r: WebResult) -> dict[str, Any]:
    return {"id": cid, "type": "web", "title": r.title, "url": r.url, "snippet": r.content[:500]}
