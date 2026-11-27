"""Liveness and readiness endpoints."""

import logging

from fastapi import APIRouter, Response, status

from app.core.config import get_settings
from app.db.session import check_database

router = APIRouter(tags=["health"])
log = logging.getLogger(__name__)


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness: the process is up. Never touches the database."""
    return {"status": "ok"}


@router.get("/health/ready")
def ready(response: Response) -> dict[str, object]:
    """Readiness: database reachable, pgvector installed, LLM key present."""
    settings = get_settings()
    try:
        db = check_database()
    except Exception as exc:  # report, don't crash the probe
        log.warning("Database readiness check failed: %s", exc.__class__.__name__)
        db = {"connected": False, "pgvector": False, "error": exc.__class__.__name__}
    ok = bool(db.get("connected")) and bool(db.get("pgvector"))
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if ok else "degraded",
        "database": db,
        "llm_configured": settings.llm_configured,
        # Provider names only, in call order; keys are never returned.
        "llm_providers": [p.name for p in settings.llm_providers],
        "web_search_provider": settings.web_search_provider,
    }
