"""Persistent conversation memory.

History is read from Postgres for ONE chat session only (chats never see each other's context), so it
survives backend restarts. Each assistant turn stores a compact `memory_note` in `extra` (e.g. the
key rows of a SQL result) so follow-ups like "what about the second one?" or "at that store" can be
resolved without re-running anything.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ChatMessage

ANSWER_CHARS = 700  # per assistant turn in the transcript given to the router/composer


@dataclass
class Turn:
    role: str
    content: str
    memory_note: str | None = None


def load_history(
    session: Session, chat_id: uuid.UUID, max_turns: int, before: uuid.UUID | None = None
) -> list[Turn]:
    """The last `max_turns` user+assistant pairs of this chat, oldest first."""
    stmt = (
        select(ChatMessage).where(ChatMessage.session_id == chat_id).order_by(ChatMessage.created_at.desc())
    )
    rows = list(session.scalars(stmt.limit(max_turns * 2 + 1)))
    if before is not None:
        rows = [m for m in rows if m.id != before]
    rows.reverse()
    return [Turn(m.role, m.content, (m.extra or {}).get("memory_note")) for m in rows[-max_turns * 2 :]]


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def transcript(turns: list[Turn], *, answer_chars: int = ANSWER_CHARS) -> str:
    """Compact text form of the history for prompts."""
    lines = []
    for t in turns:
        if t.role == "user":
            lines.append(f"User: {_clip(t.content, 400)}")
        else:
            lines.append(f"Assistant: {_clip(t.content, answer_chars)}")
            if t.memory_note:
                lines.append(f"  (data behind that answer: {_clip(t.memory_note, 600)})")
    return "\n".join(lines)


def result_memory_note(columns: list[str], rows: list[list], max_rows: int = 8) -> str:
    """'store_name=VoltKart Connaught Place, revenue=5839148.75; ...' for the first rows of a result."""
    parts = []
    for row in rows[:max_rows]:
        parts.append(", ".join(f"{c}={v}" for c, v in zip(columns, row, strict=False)))
    more = f" (+{len(rows) - max_rows} more rows)" if len(rows) > max_rows else ""
    return "; ".join(parts) + more
