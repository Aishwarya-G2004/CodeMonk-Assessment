"""The question-answering graph (LangGraph).

    START -> load_context -> route --+--> sql ------------+
                                     +--> documents ------+
                                     +--> hybrid ---------+--> END
                                     +--> web ------------+
                                     +--> conversation ---+

Every branch returns the same outputs: answer markdown, citations (only the evidence actually cited),
status, and `extra` provenance (standalone question, executed SQL, model, warnings, memory note).
"""

import logging
import time
import uuid
from collections.abc import Callable
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import UpstreamServiceError
from app.models import Document, File
from app.services.charts.spec import build_chart
from app.services.citations.builder import document_citation, table_citation, web_citation
from app.services.hybrid.composer import compose, summarize_conversation
from app.services.llm.client import LLMClient
from app.services.memory.conversation import load_history, result_memory_note, transcript
from app.services.rag.answerer import DocumentAnswerer, to_citation
from app.services.routing.router import RouteDecision, route_question
from app.services.sql_engine.catalog import load_catalog
from app.services.sql_engine.engine import SqlAnswer, SqlQueryEngine
from app.services.web_search.tavily import search_web, web_search_available

log = logging.getLogger(__name__)

EventSink = Callable[[str, str], None]  # (stage, human-readable message)


class QAState(TypedDict, total=False):
    chat_id: uuid.UUID
    question: str
    web_enabled: bool
    exclude_message_id: uuid.UUID | None
    # context
    history: str
    has_tables: bool
    has_documents: bool
    table_summary: str
    document_summary: str
    # routing
    decision: RouteDecision
    # outputs
    answer: str
    citations: list[dict[str, Any]]
    status: str  # answered | not_found | error
    extra: dict[str, Any]
    chart: dict[str, Any] | None


def _order_citations(answer: str, cites: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Cited evidence only, in order of first appearance in the answer."""
    order = []
    for cid in cites:
        pos = answer.find(f"[{cid}]")
        if pos >= 0:
            order.append((pos, cid))
    return [cites[cid] for _, cid in sorted(order)]


class QuestionGraph:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        llm: LLMClient,
        *,
        embedder=None,
        on_event: EventSink | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.llm = llm
        self.embedder = embedder
        self.emit = on_event or (lambda stage, msg: None)
        self.graph = self._build()

    # ------------------------------------------------------------------ graph
    def _build(self):
        g = StateGraph(QAState)
        g.add_node("load_context", self.load_context)
        g.add_node("route", self.route)
        for name in ("sql", "documents", "hybrid", "web", "conversation"):
            g.add_node(name, getattr(self, f"run_{name}"))
            g.add_edge(name, END)
        g.add_edge(START, "load_context")
        g.add_edge("load_context", "route")
        g.add_conditional_edges(
            "route",
            lambda s: s["decision"].route,
            {r: r for r in ("sql", "documents", "hybrid", "web", "conversation")},
        )
        return g.compile()

    def run(
        self,
        chat_id: uuid.UUID,
        question: str,
        *,
        web_enabled: bool,
        exclude_message_id: uuid.UUID | None = None,
    ) -> QAState:
        started = time.monotonic()
        state = self.graph.invoke(
            {
                "chat_id": chat_id,
                "question": question,
                "web_enabled": web_enabled,
                "exclude_message_id": exclude_message_id,
            }
        )
        state.setdefault("extra", {})["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        return state

    # ------------------------------------------------------------------ nodes
    def load_context(self, state: QAState) -> QAState:
        turns = load_history(
            self.session,
            state["chat_id"],
            self.settings.memory_window_turns,
            before=state.get("exclude_message_id"),
        )
        catalog = load_catalog(self.session)
        table_summary = "\n".join(
            f"- {t.name} ({t.row_count} rows): {', '.join(c['name'] for c in t.columns)}"
            for t in catalog.tables.values()
        )
        docs = self.session.execute(
            select(Document.title, Document.family_key, Document.document_date)
            .join(File, File.id == Document.file_id)
            .where(File.status == "ready")
            .order_by(Document.family_key, Document.document_date.desc())
        ).all()
        families: dict[str, list[str]] = {}
        titles: dict[str, str] = {}
        for title, key, d in docs:
            titles.setdefault(key, title)
            families.setdefault(key, []).append(d.isoformat() if d else "undated")
        doc_summary = "\n".join(f"- {titles[k]} (versions: {', '.join(v)})" for k, v in families.items())
        return {
            "history": transcript(turns),
            "has_tables": not catalog.is_empty,
            "has_documents": bool(docs),
            "table_summary": table_summary,
            "document_summary": doc_summary,
        }

    def route(self, state: QAState) -> QAState:
        self.emit("routing", "Understanding the question")
        decision = route_question(
            self.llm,
            state["question"],
            history=state["history"],
            table_summary=state["table_summary"],
            document_summary=state["document_summary"],
            web_enabled=state["web_enabled"],
            has_tables=state["has_tables"],
            has_documents=state["has_documents"],
        )
        log.info("Route %s (%s): %s", decision.route, decision.reason, decision.standalone_question)
        return {"decision": decision}

    def _base_extra(self, state: QAState) -> dict[str, Any]:
        d = state["decision"]
        return {
            "route": d.route,
            "standalone_question": d.standalone_question,
            "route_reason": d.reason,
            "router_fallback": d.fallback,
            "chart_request": d.chart,
        }

    def _run_sql_engine(self, question: str, state: QAState) -> SqlAnswer:
        self.emit("sql", "Querying the uploaded tables")
        return SqlQueryEngine(self.session, self.llm, self.settings).answer(
            question, state["history"] or None
        )

    def run_sql(self, state: QAState) -> QAState:
        d = state["decision"]
        extra = self._base_extra(state)
        sql = self._run_sql_engine(d.sql_question or d.standalone_question, state)
        extra.update(sql=sql.sql, sql_attempts=sql.attempts, sql_status=sql.status)
        if sql.status == "no_tables":
            return {
                "answer": "No CSV tables have been uploaded yet, so I can't answer this from data. "
                "Upload the tables and ask again.",
                "citations": [],
                "status": "not_found",
                "extra": extra,
            }
        if sql.status == "cannot_answer":
            return {
                "answer": f"I can't answer this from the uploaded tables: {sql.reason}",
                "citations": [],
                "status": "not_found",
                "extra": extra,
            }
        if sql.status != "ok":
            extra["sql_error"] = sql.reason
            return {
                "answer": "I couldn't compute this reliably from the uploaded tables (the generated query "
                "kept failing), so I won't guess. Try rephrasing the question.",
                "citations": [],
                "status": "error",
                "extra": extra,
            }
        self.emit("compose", "Writing the answer")
        composed = compose(self.llm, d.standalone_question, sql={"T1": sql}, role="router")
        extra.update(
            warnings=composed.warnings,
            model=composed.model,
            provider=composed.provider,
            memory_note=result_memory_note(sql.columns, sql.rows),
        )
        chart = build_chart(d.chart, d.standalone_question, sql) if d.chart else None
        cites = {"T1": table_citation("T1", sql)}
        citations = _order_citations(composed.answer, cites) or [cites["T1"]]
        return {
            "answer": composed.answer,
            "citations": citations,
            "status": "answered",
            "extra": extra,
            "chart": chart,
        }

    def _doc_answerer(self) -> DocumentAnswerer:
        return DocumentAnswerer(self.session, self.llm, self.settings, embedder=self.embedder)

    def run_documents(self, state: QAState) -> QAState:
        d = state["decision"]
        extra = self._base_extra(state)
        self.emit("documents", "Searching the uploaded documents")
        ans = self._doc_answerer().answer(d.doc_question or d.standalone_question, state["history"] or None)
        extra.update(warnings=ans.warnings, model=ans.model, provider=ans.provider)
        if ans.status == "no_documents":
            return {
                "answer": "No documents have been uploaded yet, so I can't answer this from them.",
                "citations": [],
                "status": "not_found",
                "extra": extra,
            }
        if ans.status != "found":
            msg = ans.answer or "I could not find this in the uploaded documents."
            if state["decision"].route == "documents" and not state["web_enabled"]:
                msg += "\n\n_Web search is off for this message, so only the uploaded files were checked._"
            return {"answer": msg, "citations": [], "status": "not_found", "extra": extra}
        return {
            "answer": ans.answer,
            "citations": [document_citation(c) for c in ans.citations],
            "status": "answered",
            "extra": extra,
        }

    def run_hybrid(self, state: QAState) -> QAState:
        d = state["decision"]
        extra = self._base_extra(state)
        sql = self._run_sql_engine(d.sql_question or d.standalone_question, state)
        extra.update(sql=sql.sql, sql_attempts=sql.attempts, sql_status=sql.status)
        self.emit("documents", "Searching the uploaded documents")
        evidence = self._doc_answerer().gather_evidence(d.doc_question or d.standalone_question)
        self.emit("compose", "Combining table results and documents")
        sql_ev = {"T1": sql} if sql.status == "ok" else {}
        composed = compose(
            self.llm, d.standalone_question, sql=sql_ev, docs=evidence, conversation=state["history"] or None
        )
        cites: dict[str, dict[str, Any]] = {}
        if sql_ev:
            cites["T1"] = table_citation("T1", sql)
            extra["memory_note"] = result_memory_note(sql.columns, sql.rows)
        for item in evidence.items:
            cites[item.id] = document_citation(to_citation(item))
        extra.update(warnings=composed.warnings, model=composed.model, provider=composed.provider)
        if sql.status != "ok":
            extra["warnings"] = [*composed.warnings, f"table query did not succeed: {sql.reason}"]
        return {
            "answer": composed.answer,
            "citations": _order_citations(composed.answer, cites),
            "status": "answered",
            "extra": extra,
        }

    def run_web(self, state: QAState) -> QAState:
        d = state["decision"]
        extra = self._base_extra(state)
        web: list = []
        note = ""
        if not web_search_available(self.settings):
            note = "\n\n_Web search is switched on, but no web search provider is configured on the server._"
        else:
            self.emit("web", "Searching the web")
            try:
                web = [
                    (f"W{i}", r)
                    for i, r in enumerate(
                        search_web(d.web_query or d.standalone_question, self.settings), start=1
                    )
                ]
            except UpstreamServiceError as exc:
                note = f"\n\n_{exc.message}_"
        evidence = None
        if d.doc_question and state["has_documents"]:
            self.emit("documents", "Searching the uploaded documents")
            evidence = self._doc_answerer().gather_evidence(d.doc_question)
        self.emit("compose", "Writing the answer")
        composed = compose(
            self.llm, d.standalone_question, docs=evidence, web=web, conversation=state["history"] or None
        )
        cites = {cid: web_citation(cid, r) for cid, r in web}
        if evidence:
            cites |= {i.id: document_citation(to_citation(i)) for i in evidence.items}
        extra.update(
            warnings=composed.warnings, model=composed.model, provider=composed.provider, web_results=len(web)
        )
        return {
            "answer": composed.answer + note,
            "citations": _order_citations(composed.answer, cites),
            "status": "answered" if web or evidence else "not_found",
            "extra": extra,
        }

    def run_conversation(self, state: QAState) -> QAState:
        extra = self._base_extra(state)
        self.emit("compose", "Reviewing this conversation")
        turns = load_history(self.session, state["chat_id"], 50, before=state.get("exclude_message_id"))
        if not turns:
            return {
                "answer": "We haven't discussed anything yet in this chat.",
                "citations": [],
                "status": "answered",
                "extra": extra,
            }
        composed = summarize_conversation(
            self.llm, state["decision"].standalone_question, transcript(turns, answer_chars=1500)
        )
        extra.update(model=composed.model, provider=composed.provider, source="conversation history")
        return {"answer": composed.answer, "citations": [], "status": "answered", "extra": extra}
