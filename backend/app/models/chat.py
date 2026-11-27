"""Chat sessions and messages: the persistent conversation memory."""

import uuid
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import CreatedAt, Timestamps, UUIDPrimaryKey

MESSAGE_ROLES = ("user", "assistant")
MESSAGE_STATUSES = ("complete", "error")


class ChatSession(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "chat_sessions"

    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New chat")

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ChatMessage.created_at",
    )


class ChatMessage(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint(f"role IN {MESSAGE_ROLES}", name="role_valid"),
        CheckConstraint(f"status IN {MESSAGE_STATUSES}", name="status_valid"),
        Index("ix_chat_messages_session_created", "session_id", "created_at"),
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="complete")
    # Bonus 8: per-message web-search state (also printed in the PDF export).
    web_search_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Which engine answered: sql | documents | hybrid | web | memory | none.
    route: Mapped[str | None] = mapped_column(String(32))
    # [{id, type: document|table|web, ...location fields}] — only evidence actually retrieved.
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    chart: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Executed SQL, standalone question rewrite, provider/model used, timings.
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    session: Mapped[ChatSession] = relationship(back_populates="messages")
