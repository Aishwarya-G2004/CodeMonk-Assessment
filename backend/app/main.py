"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import chats, export, files, health, query
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if get_settings().embedding_warmup:
        # Load the embedding model in the background so the first question is not slow.
        from app.services.embeddings.service import get_embedding_service

        get_embedding_service().warm_in_background()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="VoltKart Multi-Source Chat Assistant",
        version="0.1.0",
        description="Answers questions over uploaded CSV tables and dated documents, with citations.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(files.router)
    app.include_router(query.router)
    app.include_router(chats.router)
    app.include_router(export.router)
    return app


app = create_app()
