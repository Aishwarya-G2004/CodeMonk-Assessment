"""Chat sessions and messages, including a server-sent-events endpoint with live progress."""

import json
import queue
import threading
import uuid
from collections.abc import Iterator

from fastapi import APIRouter, status
from fastapi.responses import Response, StreamingResponse

from app.api.deps import DbSession
from app.db.session import _session_factory
from app.orchestration.chat_service import ChatService
from app.schemas.chat import (
    ChatCreate,
    ChatDetail,
    ChatRename,
    ChatSummary,
    MessageCreate,
    MessageOut,
    chat_detail,
    message_out,
)

router = APIRouter(prefix="/chats", tags=["chats"])


@router.get("", response_model=list[ChatSummary])
def list_chats(session: DbSession) -> list[ChatSummary]:
    return [
        ChatSummary(id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at, message_count=n)
        for c, n in ChatService(session).list_chats()
    ]


@router.post("", response_model=ChatDetail, status_code=status.HTTP_201_CREATED)
def create_chat(body: ChatCreate, session: DbSession) -> ChatDetail:
    service = ChatService(session)
    return chat_detail(service.get_chat(service.create_chat(body.title).id))


@router.get("/{chat_id}", response_model=ChatDetail)
def get_chat(chat_id: uuid.UUID, session: DbSession) -> ChatDetail:
    return chat_detail(ChatService(session).get_chat(chat_id))


@router.patch("/{chat_id}", response_model=ChatDetail)
def rename_chat(chat_id: uuid.UUID, body: ChatRename, session: DbSession) -> ChatDetail:
    service = ChatService(session)
    service.rename_chat(chat_id, body.title)
    return chat_detail(service.get_chat(chat_id))


@router.delete("/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chat(chat_id: uuid.UUID, session: DbSession) -> Response:
    ChatService(session).delete_chat(chat_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{chat_id}/messages", response_model=MessageOut)
def send_message(chat_id: uuid.UUID, body: MessageCreate, session: DbSession) -> MessageOut:
    """Answer and return the assistant message (blocking)."""
    return message_out(ChatService(session).send_message(chat_id, body.content, web_search=body.web_search))


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/{chat_id}/messages/stream")
def stream_message(chat_id: uuid.UUID, body: MessageCreate, session: DbSession) -> StreamingResponse:
    """Server-sent events: `stage` events while working, then one `message` (or `error`) event.

    Answers are verified (citations, numbers, versions) before they are shown, so the stream reports
    progress stages rather than unverified tokens.
    """
    ChatService(session).get_chat(chat_id)  # 404 before streaming starts
    events: queue.Queue[tuple[str, dict] | None] = queue.Queue()

    def work() -> None:
        with _session_factory()() as worker_session:  # sessions are not shared across threads
            try:
                msg = ChatService(worker_session).send_message(
                    chat_id,
                    body.content,
                    web_search=body.web_search,
                    on_event=lambda stage, text: events.put(("stage", {"stage": stage, "message": text})),
                )
                events.put(("message", message_out(msg).model_dump(mode="json")))
            except Exception as exc:  # pragma: no cover - send_message already stores failures
                events.put(("error", {"message": getattr(exc, "message", "Something went wrong.")}))
            finally:
                events.put(None)

    threading.Thread(target=work, name=f"chat-{chat_id}", daemon=True).start()

    def stream() -> Iterator[str]:
        yield _sse("stage", {"stage": "received", "message": "Question received"})
        while (item := events.get()) is not None:
            yield _sse(*item)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
