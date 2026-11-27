"""Chart specs built deterministically from SQL result rows (bonus 10).

No model writes chart values: the data points are the executed query's rows, so every bar/point
matches the cited table result exactly. The chart cites the same [T#] as the answer.
"""

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.citations.builder import json_value
from app.services.sql_engine.engine import SqlAnswer

MAX_POINTS = 50
_LEAD = re.compile(
    r"^\s*(please\s+)?(show|plot|draw|create|make|give|display)(\s+me)?\s+(a|an|the)?\s*"
    r"(bar|line|pie)?\s*(chart|graph|plot)?\s*(of|for|showing)?\s*",
    re.IGNORECASE,
)
_TOP_N = re.compile(r"\btop\s+(\d{1,3})\b", re.IGNORECASE)
_ACRONYMS = {"inr": "(INR)", "usd": "(USD)", "id": "ID", "pct": "%"}


def _number(v: Any) -> Decimal | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        return Decimal(str(json_value(v)))
    except (InvalidOperation, ValueError):
        return None


def humanize(column: str) -> str:
    words = [_ACRONYMS.get(w, w) for w in column.split("_") if w]
    text = " ".join(words)
    return text[:1].upper() + text[1:] if text else column


def chart_title(question: str) -> str:
    title = _LEAD.sub("", question.strip()).rstrip("?.! ")
    return (title[:1].upper() + title[1:]) if title else "Chart"


def build_chart(
    chart_type: str, question: str, ans: SqlAnswer, citation_id: str = "T1"
) -> dict[str, Any] | None:
    if not ans.rows or not ans.columns:
        return None
    numeric = [
        i
        for i, c in enumerate(ans.columns)
        if all(_number(r[i]) is not None for r in ans.rows if r[i] is not None)
        and any(r[i] is not None for r in ans.rows)
        and not (c == "id" or c.endswith("_id"))
    ]
    labels = [i for i in range(len(ans.columns)) if i not in numeric]
    # Prefer a readable label (store_name) over an identifier (store_id) for the x axis.
    readable = [i for i in labels if not ans.columns[i].endswith("_id")]
    x = (readable or labels or [0])[0]
    series = [i for i in numeric if i != x]
    if not series:
        return None
    if chart_type == "pie":
        series = series[:1]

    rows = ans.rows
    if m := _TOP_N.search(question):
        rows = rows[: int(m.group(1))]
    rows = rows[:MAX_POINTS]

    x_key = ans.columns[x]
    data = []
    for r in rows:
        point: dict[str, Any] = {x_key: str(json_value(r[x]))}
        for i in series:
            n = _number(r[i])
            point[ans.columns[i]] = float(n) if n is not None else 0.0
        data.append(point)
    return {
        "type": chart_type,
        "title": chart_title(question),
        "x_key": x_key,
        "x_label": humanize(x_key),
        "series": [{"key": ans.columns[i], "label": humanize(ans.columns[i])} for i in series],
        "y_label": humanize(ans.columns[series[0]]) if len(series) == 1 else "Value",
        "data": data,
        "citation_id": citation_id,
    }
