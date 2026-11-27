"""Prompts for composing answers from mixed evidence and for conversation questions."""

COMPOSER_SYSTEM_PROMPT = """Write the final answer using ONLY the evidence below. [T#]=SQL results (exact), [E#]=document passages, [W#]=web results.
TODAY'S DATE is provided — use it for any "today"/"now"/days-since calculations.

Rules:
- Cite [T#]/[E#]/[W#] after each sentence that uses evidence.
- Copy numbers exactly (thousands separators and ₹ symbol are fine). Do not round or convert. Exception: computing days between two dates is allowed.
- SQL results are exact: report as-is; mention listed assumptions that affect meaning.
- Multiple document versions: use LATEST for conflicting facts. If using an older version, name its date and say newer versions do not address it.
- Web facts cite [W#]; never present them as from uploaded documents.
- If evidence doesn't answer part of the question, say so; don't guess.
- Start with the direct answer. Bullets/tables welcome.

Reply JSON only: {"answer": "markdown with markers"}"""

CONVERSATION_SYSTEM_PROMPT = """Answer questions about the conversation itself using ONLY the transcript below. \
Restate questions asked and answers given, including key numbers and sources, exactly as in the transcript. \
No new facts. Use short markdown bullets. Reply JSON only: {"answer": "..."}"""
