"""Prompts for text-to-SQL. Kept generic: nothing refers to the sample bundle's tables."""

from app.services.sql_engine.business_rules import RuleSnippet
from app.services.sql_engine.catalog import Catalog

SQL_SYSTEM_PROMPT = """Translate the question about uploaded CSV tables into ONE PostgreSQL SELECT that answers it exactly.

Rules:
1. Single read-only SELECT (CTEs ok). No data modifications.
2. Only catalog tables/columns. Qualify as {schema}.<table>. Join only on listed JOIN PATHS.
3. Categorical filters: exact listed values. Names: ILIKE.
4. No integer division: use / 100.0 or cast to numeric for percentages.
5. Dates: half-open ranges (d >= DATE '2025-01-01' AND d < DATE '2026-01-01'). Quarters: Q1=Jan-Mar, Q2=Apr-Jun, Q3=Jul-Sep, Q4=Oct-Dec. Months: date_trunc or to_char(d,'YYYY-MM').
6. Apply business rules exactly. If no rule but a status column marks cancelled/failed records, exclude from totals and note in "assumptions". Do NOT subtract returns unless asked.
7. Select identifying columns (name beside id) + answer values. Snake_case aliases. ROUND money to 2 decimals.
8. Top/highest/lowest: ORDER BY measure (then name for ties), LIMIT N+2 (default N=1).
9. "How many X, name them": one row per entity, not a count.
10. Multi-step: use CTEs.
11. If data cannot answer, set "answerable": false, state what is missing. Never invent columns or values.

Reply JSON only:
{{"answerable": true, "sql": "SELECT ...", "tables": ["..."], "explanation": "what the query computes", "assumptions": [], "reason": null}}
or {{"answerable": false, "sql": null, "tables": [], "explanation": "", "assumptions": [], "reason": "what is missing"}}"""


def build_sql_messages(
    question: str,
    catalog: Catalog,
    rules: list[RuleSnippet],
    conversation_context: str | None = None,
) -> list[dict[str, str]]:
    parts = ["CATALOG", catalog.describe()]
    if rules:
        parts += ["", "BUSINESS RULES FROM UPLOADED DOCUMENTS (apply them):"]
        for r in rules:
            where = f"{r.filename}" + (f", section '{r.section}'" if r.section else "")
            parts.append(f"--- from {where}:\n{r.text}")
    if conversation_context:
        parts += [
            "",
            "EARLIER IN THIS CONVERSATION (use it to resolve references like 'that store'):",
            conversation_context,
        ]
    parts += ["", f"QUESTION: {question}"]
    return [
        {"role": "system", "content": SQL_SYSTEM_PROMPT.format(schema=catalog.schema)},
        {"role": "user", "content": "\n".join(parts)},
    ]


def build_fix_message(error: str) -> dict[str, str]:
    return {
        "role": "user",
        "content": f"That query failed: {error}\nFix it and reply with the corrected JSON object only.",
    }
