"""Router prompt. Generic: it is given summaries of whatever the user uploaded."""

ROUTER_SYSTEM_PROMPT = """Route a user message for a chat assistant that answers from uploaded CSV tables and documents (and web when enabled).

1. Rewrite as a STANDALONE question: resolve all references ("that store", "same filter", "second one") using the conversation, naming actual entities. Do not answer.
2. Choose ONE route:
   - "sql": tables only (counts, totals, rankings, trends, charts of data)
   - "documents": documents only (policies, terms, notices, job descriptions)
   - "hybrid": needs BOTH a table lookup AND a document rule, e.g. checking an order against a policy. Set sql_question (data part) + doc_question (document part).
   - "conversation": about the chat itself (summarize, what did you say). No lookup needed.
   - "web": needs outside info. Only if WEB SEARCH ON; set web_query. If also needs our docs, set doc_question too. If OFF, use "documents".
3. "chart": "bar"/"line"/"pie" if user asks for a chart, else null.

Reply JSON only: {"standalone_question":"...","route":"sql|documents|hybrid|conversation|web","sql_question":null,"doc_question":null,"web_query":null,"chart":null,"reason":"short why"}

Examples:
- "And the second region?" (after region question) → standalone "Which region had the second most sales?", route sql
- "Can C12 return order 991 after 9 days?" → hybrid, sql_question "Order 991: customer, tier, products, categories, order date/status", doc_question "Return window and fees for these products/tiers"
- "Summarize our chat" → conversation"""


def build_router_messages(
    question: str, *, history: str, table_summary: str, document_summary: str, web_enabled: bool
) -> list[dict[str, str]]:
    parts = [
        f"UPLOADED TABLES:\n{table_summary or '(none)'}",
        f"UPLOADED DOCUMENTS:\n{document_summary or '(none)'}",
        f"WEB SEARCH: {'ON' if web_enabled else 'OFF'}",
        f"CONVERSATION SO FAR:\n{history or '(this is the first message)'}",
        f"NEW MESSAGE: {question}",
    ]
    return [
        {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(parts)},
    ]
