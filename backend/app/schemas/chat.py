"""API models for chats and messages."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models import ChatMessage, ChatSession


class ChatCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ChatRename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    web_search: bool = False


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    status: str
    created_at: datetime
    web_search_enabled: bool
    route: str | None
    citations: list[dict[str, Any]]
    chart: dict[str, Any] | None
    extra: dict[str, Any]


class ChatSummary(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int


class ChatDetail(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[MessageOut]


def message_out(m: ChatMessage) -> MessageOut:
    return MessageOut(
        id=m.id,
        role=m.role,
        content=m.content,
        status=m.status,
        created_at=m.created_at,
        web_search_enabled=m.web_search_enabled,
        route=m.route,
        citations=m.citations or [],
        chart=m.chart,
        extra=m.extra or {},
    )


def chat_detail(c: ChatSession) -> ChatDetail:
    return ChatDetail(
        id=c.id,
        title=c.title,
        created_at=c.created_at,
        updated_at=c.updated_at,
        messages=[message_out(m) for m in c.messages],
    )
