"""PDF export: every message, timestamps, web-search state, citations and charts (read back from the PDF)."""

import re

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.models import ChatMessage, ChatSession

pytestmark = pytest.mark.db

DOC_CITE = {
    "id": "E2",
    "type": "document",
    "file_id": "00000000-0000-0000-0000-000000000000",
    "filename": "Policy_2024-04-01.pdf",
    "title": "Policy",
    "document_date": "2024-04-01",
    "date_label": "Document Date",
    "version_label": "1.0",
    "section": "4. Damaged on Delivery",
    "page": 1,
    "quote": "Report within 48 hours.",
    "version_status": "superseded",
    "latest_filename": "Policy_2025-09-01.txt",
    "latest_date": "2025-09-01",
}
TABLE_CITE = {
    "id": "T1",
    "type": "table",
    "tables": ["orders", "stores"],
    "sql": "SELECT store_name, SUM(x)\nFROM t",
    "explanation": "Revenue per store",
    "assumptions": [],
    "columns": ["store_name", "revenue"],
    "rows": [["Connaught Place", "5839148.75"]],
    "row_count": 1,
    "truncated": False,
    "business_rules": [
        {
            "filename": "DATA_DICTIONARY.md",
            "section": "tables/",
            "page": None,
            "document_date": None,
            "text": "Revenue = ...",
        }
    ],
}
CHART = {
    "type": "bar",
    "title": "Revenue by store",
    "x_key": "store_name",
    "x_label": "Store name",
    "series": [{"key": "revenue", "label": "Revenue"}],
    "y_label": "Revenue",
    "data": [{"store_name": "Connaught Place", "revenue": 5839148.75}],
    "citation_id": "T1",
}


def test_export_contains_messages_citations_chart_and_web_state(db_session):
    chat = ChatSession(title="Chat 1")
    db_session.add(chat)
    db_session.flush()
    msgs = [
        ChatMessage(
            session_id=chat.id, role="user", content="Which store led? ₹ check", web_search_enabled=False
        ),
        ChatMessage(
            session_id=chat.id,
            role="assistant",
            route="sql",
            content="**Connaught Place** led [T1].\n\n"
            "| Store | Revenue |\n|---|---|\n| Connaught Place | 5,839,148.75 |",
            citations=[TABLE_CITE],
            chart=CHART,
        ),
        ChatMessage(session_id=chat.id, role="user", content="Damaged items?", web_search_enabled=True),
        ChatMessage(
            session_id=chat.id,
            role="assistant",
            route="documents",
            content="- Within 48 hours [E2].",
            citations=[DOC_CITE],
            web_search_enabled=True,
        ),
        ChatMessage(
            session_id=chat.id, role="assistant", status="error", content="The model is unavailable."
        ),
    ]
    for m in msgs:
        db_session.add(m)
        db_session.flush()
    db_session.commit()

    from app.main import create_app

    resp = TestClient(create_app()).get(f"/chats/{chat.id}/export.pdf")
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/pdf"
    assert 'filename="Chat_1.pdf"' in resp.headers["content-disposition"]
    pdf = pymupdf.open(stream=resp.content, filetype="pdf")
    text = " ".join(" ".join(page.get_text() for page in pdf).split())  # normalise PDF line wrapping
    for expected in [
        "Which store led? ₹ check",
        "web search off",
        "web search on",
        "answered from tables",
        "Connaught Place",
        "5,839,148.75",  # markdown table rendered
        "Tables: orders, stores",
        "SELECT store_name",
        "DATA_DICTIONARY.md",  # table citation with SQL
        "Policy_2024-04-01.pdf",
        "Document Date: 2024-04-01",
        "4. Damaged on Delivery",
        "page 1",
        "OLDER version (latest is 2025-09-01",
        "The model is unavailable.",
    ]:
        assert expected in text, expected
    assert text.index("Which store led?") < text.index("Damaged items?")  # order kept
    assert sum(len(p.get_images()) for p in pdf) == 1  # the chart
    # Every message has a header with its timestamp.
    assert len(re.findall(r"User - \d{2} \w{3} \d{4}", text)) == 2
    assert len(re.findall(r"Assistant - \d{2} \w{3} \d{4}", text)) == 3


def test_export_unknown_chat_is_404(db_session):
    from app.main import create_app

    resp = TestClient(create_app()).get("/chats/00000000-0000-0000-0000-000000000000/export.pdf")
    assert resp.status_code == 404
