"""Question router: one small-model call that resolves follow-ups and picks the engines to use.

Output (validated): a standalone rewrite of the question, the route, sub-questions for hybrid
questions, and whether a chart was asked for. Deterministic guards apply afterwards:
  * web search is only possible when the user enabled it for this message and a provider exists;
  * a route whose sources are not uploaded falls back to one that can say so;
  * if the router call fails, a keyword heuristic decides, so a chat never dies on routing.
"""

import logging
import re
from typing import Literal

from pydantic import BaseModel, Field

from app.core.errors import UpstreamServiceError
from app.services.llm.client import LLMClient
from app.services.routing.prompts import build_router_messages

log = logging.getLogger(__name__)

Route = Literal["sql", "documents", "hybrid", "conversation", "web"]
ChartType = Literal["bar", "line", "pie"]


class RouteDecision(BaseModel):
    standalone_question: str
    route: Route
    sql_question: str | None = None  # for sql / hybrid
    doc_question: str | None = None  # for documents / hybrid / web comparisons
    web_query: str | None = None  # for web
    chart: ChartType | None = None
    reason: str = ""
    fallback: bool = Field(default=False, description="True when the heuristic decided")


_CHART = re.compile(r"\b(bar|line|pie)\s+(chart|graph|plot)\b", re.IGNORECASE)
_META = re.compile(r"\b(summari[sz]e|recap|what (did|have) we (discuss|talk)|so far)\b", re.IGNORECASE)
_TABLEISH = re.compile(
    r"\b(how many|total|sum|average|avg|top \d+|highest|lowest|most|least|revenue|sales|count|per month|"
    r"by region|by category|orders?|customers?|stores?|products?)\b",
    re.IGNORECASE,
)


def heuristic_route(question: str, *, has_tables: bool, has_documents: bool) -> RouteDecision:
    chart = _CHART.search(question)
    if _META.search(question):
        route: Route = "conversation"
    elif has_tables and (_TABLEISH.search(question) or chart):
        route = "sql"
    else:
        route = "documents" if has_documents else ("sql" if has_tables else "documents")
    return RouteDecision(
        standalone_question=question,
        route=route,
        sql_question=question if route == "sql" else None,
        doc_question=question if route == "documents" else None,
        chart=chart.group(1).lower() if chart else None,  # type: ignore[arg-type]
        reason="keyword heuristic (router unavailable)",
        fallback=True,
    )


def apply_guards(
    d: RouteDecision, *, question: str, web_enabled: bool, has_tables: bool, has_documents: bool
) -> RouteDecision:
    d.standalone_question = d.standalone_question.strip() or question
    if d.route == "web" and not web_enabled:
        # Web search is off for this message: answer from uploads only (which may say "not found").
        d.route, d.doc_question = "documents", d.doc_question or d.standalone_question
        d.reason += " | web disabled -> documents"
    if d.route == "hybrid" and not (has_tables and has_documents):
        d.route = "sql" if has_tables else "documents"
    if d.route == "sql" and not has_tables and has_documents:
        d.route = "documents"
    if d.route == "documents" and not has_documents and has_tables:
        d.route, d.sql_question = "sql", d.sql_question or d.standalone_question
    if d.route in ("sql", "hybrid") and not d.sql_question:
        d.sql_question = d.standalone_question
    if d.route in ("documents", "hybrid") and not d.doc_question:
        d.doc_question = d.standalone_question
    if d.route == "web" and not d.web_query:
        d.web_query = d.standalone_question
    if d.chart is None and (m := _CHART.search(question)):
        d.chart = m.group(1).lower()  # type: ignore[assignment]
    return d


def route_question(
    llm: LLMClient,
    question: str,
    *,
    history: str,
    table_summary: str,
    document_summary: str,
    web_enabled: bool,
    has_tables: bool,
    has_documents: bool,
) -> RouteDecision:
    messages = build_router_messages(
        question,
        history=history,
        table_summary=table_summary,
        document_summary=document_summary,
        web_enabled=web_enabled,
    )
    try:
        decision, _ = llm.complete_json(messages, RouteDecision, role="router")
    except UpstreamServiceError:
        log.warning("Router unavailable; using heuristic routing")
        decision = heuristic_route(question, has_tables=has_tables, has_documents=has_documents)
    return apply_guards(
        decision,
        question=question,
        web_enabled=web_enabled,
        has_tables=has_tables,
        has_documents=has_documents,
    )
