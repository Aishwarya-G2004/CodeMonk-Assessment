"""Web search (bonus feature) via the Tavily API.

Only ever called when the user switched web search ON for that message *and* WEB_SEARCH_PROVIDER=tavily
with a key configured; the router guard and the orchestrator both enforce this.
"""

import logging

import httpx

from app.core.config import Settings
from app.core.errors import UpstreamServiceError
from app.services.citations.builder import WebResult

log = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"


def web_search_available(settings: Settings) -> bool:
    key = settings.tavily_api_key
    return (
        settings.web_search_provider == "tavily" and key is not None and bool(key.get_secret_value().strip())
    )


def search_web(
    query: str, settings: Settings, *, max_results: int = 5, client: httpx.Client | None = None
) -> list[WebResult]:
    if not web_search_available(settings):
        raise UpstreamServiceError(
            "Web search is not configured (set WEB_SEARCH_PROVIDER=tavily and TAVILY_API_KEY)."
        )
    assert settings.tavily_api_key is not None
    http = client or httpx.Client(timeout=20)
    try:
        resp = http.post(
            TAVILY_URL,
            json={
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
                "include_answer": False,
            },
            headers={"Authorization": f"Bearer {settings.tavily_api_key.get_secret_value()}"},
        )
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("Web search failed: %s", type(exc).__name__)
        raise UpstreamServiceError("Web search failed; please try again.") from exc
    finally:
        if client is None:
            http.close()
    results = []
    for item in resp.json().get("results", []):
        url, title = item.get("url"), item.get("title") or item.get("url")
        if url:
            results.append(WebResult(title=title, url=url, content=(item.get("content") or "").strip()))
    return results
