"""Chat sessions and messages: persistence around the question graph.

The user message is committed before any processing, and the assistant message after, each with its
own timestamp, so the stored history is complete and ordered even if processing fails midway; a
failure is stored as an assistant message with status "error" and a readable explanation.
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.core.errors import AppError, NotFoundError
from app.models import ChatMessage, ChatSession
from app.orchestration.graph import EventSink, QuestionGraph
from app.services.llm.client import LLMClient

log = logging.getLogger(__name__)

TITLE_CHARS = 60


def _now() -> datetime:
    return datetime.now(UTC)


def default_title(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= TITLE_CHARS else text[: TITLE_CHARS - 1].rstrip() + "…"


class ChatService:
    def __init__(
        self, session: Session, settings: Settings | None = None, llm: LLMClient | None = None, embedder=None
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.llm = llm or LLMClient(self.settings)
        self.embedder = embedder

    # ------------------------------------------------------------------ sessions
    def create_chat(self, title: str | None = None) -> ChatSession:
        chat = ChatSession(title=(title or "New chat").strip()[:200] or "New chat")
        self.session.add(chat)
        self.session.commit()
        return chat

    def list_chats(self) -> list[tuple[ChatSession, int]]:
        counts = (
            select(ChatMessage.session_id, func.count().label("n"))
            .group_by(ChatMessage.session_id)
            .subquery()
        )
        rows = self.session.execute(
            select(ChatSession, func.coalesce(counts.c.n, 0))
            .outerjoin(counts, counts.c.session_id == ChatSession.id)
            .order_by(ChatSession.updated_at.desc())
        ).all()
        return [(chat, int(n)) for chat, n in rows]

    def get_chat(self, chat_id: uuid.UUID) -> ChatSession:
        chat = self.session.scalar(
            select(ChatSession)
            .where(ChatSession.id == chat_id)
            .options(selectinload(ChatSession.messages))
            # Refresh objects already in this session; otherwise a previously loaded (now stale)
            # message list would be returned.
            .execution_options(populate_existing=True)
        )
        if chat is None:
            raise NotFoundError("Chat not found.", details={"chat_id": str(chat_id)})
        return chat

    def rename_chat(self, chat_id: uuid.UUID, title: str) -> ChatSession:
        chat = self.get_chat(chat_id)
        chat.title = title.strip()[:200] or chat.title
        self.session.commit()
        return chat

    def delete_chat(self, chat_id: uuid.UUID) -> None:
        self.session.delete(self.get_chat(chat_id))
        self.session.commit()

    # ------------------------------------------------------------------ messages
    def send_message(
        self, chat_id: uuid.UUID, content: str, *, web_search: bool = False, on_event: EventSink | None = None
    ) -> ChatMessage:
        chat = self.get_chat(chat_id)
        is_first = not chat.messages
        user_msg = ChatMessage(
            session_id=chat.id,
            role="user",
            content=content.strip(),
            web_search_enabled=web_search,
            created_at=_now(),
        )
        self.session.add(user_msg)
        if is_first and chat.title == "New chat":
            chat.title = default_title(content)
        chat.updated_at = _now()
        self.session.commit()

        if hasattr(self.llm, "reset_usage"):
            self.llm.reset_usage()  # token usage is reported per message
        graph = QuestionGraph(
            self.session, self.settings, self.llm, embedder=self.embedder, on_event=on_event
        )
        try:
            state = graph.run(
                chat.id, user_msg.content, web_enabled=web_search, exclude_message_id=user_msg.id
            )
            reply = ChatMessage(
                session_id=chat.id,
                role="assistant",
                content=state["answer"],
                status="complete" if state["status"] != "error" else "error",
                web_search_enabled=web_search,
                route=state["extra"].get("route"),
                citations=state["citations"],
                chart=state.get("chart"),
                extra={
                    **state["extra"],
                    "outcome": state["status"],
                    "llm_usage": dict(getattr(self.llm, "usage", {}) or {}),
                },
                created_at=_now(),
            )
        except Exception as exc:  # store a readable failure instead of losing the turn
            self.session.rollback()
            if not isinstance(exc, AppError):
                log.exception("Answering failed in chat %s", chat.id)
            reply = ChatMessage(
                session_id=chat.id,
                role="assistant",
                content=(
                    exc.message
                    if isinstance(exc, AppError)
                    else "Something went wrong while answering. Please try again."
                ),
                status="error",
                web_search_enabled=web_search,
                citations=[],
                extra={"error": type(exc).__name__},
                created_at=_now(),
            )
        self.session.add(reply)
        chat = self.session.get(ChatSession, chat.id)
        assert chat is not None
        chat.updated_at = _now()
        self.session.commit()
        return reply
