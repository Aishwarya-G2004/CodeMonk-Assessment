"""Question -> validated SQL -> exact rows, with self-correction and full provenance.

The result carries everything needed for a table citation: the SQL actually executed, the
tables it read, the business-rule passages applied, and the raw result rows.
"""

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_readonly_engine
from app.services.llm.client import LLMClient
from app.services.sql_engine.business_rules import RuleSnippet, find_business_rules
from app.services.sql_engine.catalog import load_catalog
from app.services.sql_engine.executor import SqlExecutionError, execute_readonly
from app.services.sql_engine.prompts import build_fix_message, build_sql_messages
from app.services.sql_engine.validator import SqlValidationError, validate_sql

log = logging.getLogger(__name__)


class SqlPlan(BaseModel):
    """What the model must return."""

    answerable: bool = True
    sql: str | None = None
    tables: list[str] = Field(default_factory=list)
    explanation: str = ""
    assumptions: list[str] = Field(default_factory=list)
    reason: str | None = None


@dataclass
class SqlAnswer:
    status: Literal["ok", "cannot_answer", "no_tables", "error"]
    question: str
    sql: str | None = None
    tables: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    truncated: bool = False
    explanation: str = ""
    assumptions: list[str] = field(default_factory=list)
    rules: list[RuleSnippet] = field(default_factory=list)
    reason: str | None = None  # why it could not be answered / last error
    attempts: int = 0
    provider: str | None = None
    model: str | None = None
    elapsed_ms: int = 0

    @property
    def row_count(self) -> int:
        return len(self.rows)


class SqlQueryEngine:
    def __init__(
        self, session: Session, llm: LLMClient | None = None, settings: Settings | None = None
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.llm = llm or LLMClient(self.settings)

    def answer(self, question: str, conversation_context: str | None = None) -> SqlAnswer:
        started = time.monotonic()
        catalog = load_catalog(self.session)
        if catalog.is_empty:
            return SqlAnswer(
                status="no_tables", question=question, reason="No CSV tables have been uploaded yet."
            )
        rules = find_business_rules(self.session, question, catalog)
        messages = build_sql_messages(question, catalog, rules, conversation_context)
        result = SqlAnswer(status="error", question=question, rules=rules)

        for attempt in range(1, self.settings.sql_max_attempts + 1):
            result.attempts = attempt
            plan, resp = self.llm.complete_json(messages, SqlPlan)
            result.provider, result.model = resp.provider, resp.model
            if not plan.answerable or not plan.sql:
                result.status = "cannot_answer"
                result.reason = plan.reason or "The uploaded tables do not contain the data needed."
                break
            try:
                validated = validate_sql(
                    plan.sql,
                    allowed_tables=set(catalog.tables),
                    schema=catalog.schema,
                    row_cap=self.settings.sql_row_limit,
                )
                executed = execute_readonly(get_readonly_engine(), validated, self.settings)
            except (SqlValidationError, SqlExecutionError) as exc:
                log.info("SQL attempt %d failed: %s", attempt, exc)
                result.reason = str(exc)
                result.sql = plan.sql
                messages = [
                    *messages,
                    {"role": "assistant", "content": json.dumps(plan.model_dump())},
                    build_fix_message(str(exc)),
                ]
                continue
            result.status = "ok"
            result.sql = validated.sql
            result.tables = validated.tables
            result.columns, result.rows, result.truncated = (
                executed.columns,
                executed.rows,
                executed.truncated,
            )
            result.explanation, result.assumptions = plan.explanation, plan.assumptions
            result.reason = None
            break

        result.elapsed_ms = int((time.monotonic() - started) * 1000)
        return result
