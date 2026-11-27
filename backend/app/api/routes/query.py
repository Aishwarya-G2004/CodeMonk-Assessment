"""Direct access to the SQL engine (used for inspection and tests; chat uses it via the router)."""

from datetime import date
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.deps import DbSession
from app.services.rag.answerer import DocumentAnswerer
from app.services.sql_engine.engine import SqlQueryEngine

router = APIRouter(prefix="/query", tags=["query"])


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class RuleOut(BaseModel):
    filename: str
    section: str | None
    page: int | None
    document_date: date | None
    text: str


class SqlQueryResponse(BaseModel):
    status: str
    question: str
    sql: str | None
    tables: list[str]
    columns: list[str]
    rows: list[list[Any]]  # Decimals serialize as exact strings
    row_count: int
    truncated: bool
    explanation: str
    assumptions: list[str]
    business_rules: list[RuleOut]
    reason: str | None
    attempts: int
    model: str | None
    elapsed_ms: int


@router.post("/sql", response_model=SqlQueryResponse)
def run_sql_question(body: QuestionRequest, session: DbSession) -> SqlQueryResponse:
    a = SqlQueryEngine(session).answer(body.question)
    return SqlQueryResponse(
        status=a.status,
        question=a.question,
        sql=a.sql,
        tables=a.tables,
        columns=a.columns,
        rows=a.rows,
        row_count=a.row_count,
        truncated=a.truncated,
        explanation=a.explanation,
        assumptions=a.assumptions,
        business_rules=[
            RuleOut(
                filename=r.filename,
                section=r.section,
                page=r.page,
                document_date=r.document_date,
                text=r.text,
            )
            for r in a.rules
        ],
        reason=a.reason,
        attempts=a.attempts,
        model=a.model,
        elapsed_ms=a.elapsed_ms,
    )


class DocCitationOut(BaseModel):
    id: str
    filename: str
    title: str
    document_date: date | None
    date_label: str | None
    version_label: str | None
    section: str | None
    page: int | None
    quote: str
    version_status: str
    latest_filename: str | None
    latest_date: date | None


class DocQueryResponse(BaseModel):
    status: str
    question: str
    answer: str
    citations: list[DocCitationOut]
    warnings: list[str]
    model: str | None
    elapsed_ms: int


@router.post("/documents", response_model=DocQueryResponse)
def run_document_question(body: QuestionRequest, session: DbSession) -> DocQueryResponse:
    a = DocumentAnswerer(session).answer(body.question)
    return DocQueryResponse(
        status=a.status,
        question=a.question,
        answer=a.answer,
        citations=[
            DocCitationOut(**{k: getattr(c, k) for k in DocCitationOut.model_fields}) for c in a.citations
        ],
        warnings=a.warnings,
        model=a.model,
        elapsed_ms=a.elapsed_ms,
    )
