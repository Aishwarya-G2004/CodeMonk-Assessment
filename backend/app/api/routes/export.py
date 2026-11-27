"""Chat export as PDF."""

import re
import uuid

from fastapi import APIRouter
from fastapi.responses import Response

from app.api.deps import DbSession
from app.orchestration.chat_service import ChatService
from app.services.export.pdf import render_chat_pdf

router = APIRouter(prefix="/chats", tags=["export"])


@router.get("/{chat_id}/export.pdf")
def export_chat(chat_id: uuid.UUID, session: DbSession) -> Response:
    chat = ChatService(session).get_chat(chat_id)
    pdf = render_chat_pdf(chat)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", chat.title).strip("_")[:60] or "chat"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'},
    )
