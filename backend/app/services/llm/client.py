"""OpenAI-compatible LLM client with retries and provider failover (Groq -> Gemini).

- Transient errors (429 rate limit, timeouts, connection errors, 5xx) are retried with
  exponential backoff on the same provider, then the next provider is tried.
- Errors that another provider might not have (401/403 bad key, 404 unknown model) skip straight
  to the next provider. A 400 (our request is malformed) is raised immediately.
- `complete_json` asks for a JSON object and validates it into a Pydantic model; if the reply is
  not valid it asks once more, quoting the validation error.
"""

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Literal, TypeVar

import openai
from openai import OpenAI
from pydantic import BaseModel, ValidationError

from app.core.config import LLMProviderConfig, Settings, get_settings
from app.core.errors import UpstreamServiceError

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
ModelRole = Literal["main", "router"]

_TRANSIENT = (
    openai.RateLimitError,
    openai.APITimeoutError,
    openai.APIConnectionError,
    openai.InternalServerError,
)
_SKIP_PROVIDER = (openai.AuthenticationError, openai.PermissionDeniedError, openai.NotFoundError)


@dataclass
class LLMResponse:
    content: str
    provider: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int = 0


def rate_limit_delay(exc: Exception) -> float | None:
    """Seconds the provider asks us to wait, from Retry-After or x-ratelimit-reset-* headers."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) or {}
    if (value := headers.get("retry-after")) is not None:
        try:
            return float(value)
        except ValueError:
            pass
    waits = []
    for name in ("x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        raw = headers.get(name)
        if not raw:
            continue
        total, matched = 0.0, False
        for amount, unit in re.findall(r"([\d.]+)(ms|h|m|s)", raw):
            matched = True
            total += float(amount) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]
        if matched:
            waits.append(total)
    return min(waits) if waits else None


class LLMClient:
    def __init__(self, settings: Settings | None = None, *, backoff_base: float = 1.5) -> None:
        self.settings = settings or get_settings()
        self.backoff_base = backoff_base
        self._clients: dict[str, OpenAI] = {}
        self.reset_usage()

    def reset_usage(self) -> None:
        self.usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "models": []}

    def _record(self, label: str, prompt: int | None, completion: int | None) -> None:
        self.usage["calls"] += 1
        self.usage["prompt_tokens"] += prompt or 0
        self.usage["completion_tokens"] += completion or 0
        if label not in self.usage["models"]:
            self.usage["models"].append(label)

    def _client(self, provider: LLMProviderConfig) -> OpenAI:
        if provider.name not in self._clients:
            self._clients[provider.name] = OpenAI(
                base_url=provider.base_url,
                api_key=provider.api_key.get_secret_value(),
                timeout=self.settings.llm_timeout_seconds,
                max_retries=0,  # retries are handled here, across providers
            )
        return self._clients[provider.name]

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        role: ModelRole = "main",
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        providers = self.settings.llm_providers
        if not providers:
            raise UpstreamServiceError(
                "No LLM provider is configured. Set GROQ_API_KEY and/or GEMINI_API_KEY in .env."
            )
        failures: list[str] = []
        longest_wait: float | None = None
        for provider in providers:
            model = provider.router_model if role == "router" else provider.model
            kwargs: dict = {
                "model": model,
                "messages": messages,
                "temperature": self.settings.llm_temperature if temperature is None else temperature,
            }
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            if max_tokens:
                kwargs["max_tokens"] = max_tokens
            effort = provider.router_reasoning_effort if role == "router" else provider.reasoning_effort
            if effort:
                kwargs["reasoning_effort"] = effort

            for attempt in range(1, self.settings.llm_max_retries + 1):
                started = time.monotonic()
                try:
                    resp = self._client(provider).chat.completions.create(**kwargs)
                except _TRANSIENT as exc:
                    failures.append(f"{provider.name}: {type(exc).__name__}")
                    delay = self.backoff_base * 2 ** (attempt - 1)
                    if isinstance(exc, openai.RateLimitError):
                        asked = rate_limit_delay(exc)
                        cap = self.settings.llm_rate_limit_max_wait_seconds
                        log.warning("LLM %s rate limit: %s", provider.name, str(exc)[:300])
                        if asked is not None and asked > cap:
                            longest_wait = max(longest_wait or 0.0, asked)
                            # Waiting would not help within the cap: try the next provider, or stop now
                            # with an honest message instead of sleeping for minutes.
                            log.warning("LLM %s asks for %.0fs; not waiting", provider.name, asked)
                            break
                        delay = min(cap, (asked + 0.5) if asked is not None else delay)
                    log.warning(
                        "LLM %s/%s %s (attempt %d); retrying in %.1fs",
                        provider.name,
                        model,
                        type(exc).__name__,
                        attempt,
                        delay,
                    )
                    if attempt < self.settings.llm_max_retries:
                        time.sleep(delay)
                    continue
                except openai.BadRequestError as exc:
                    # Groq rejects JSON-mode output that is not valid JSON with a 400; hand the
                    # failed text back so complete_json can ask for a corrected reply.
                    body = exc.body if isinstance(exc.body, dict) else {}
                    error = body.get("error", body) if isinstance(body.get("error", body), dict) else {}
                    if json_mode and (
                        error.get("code") == "json_validate_failed" or "json_validate_failed" in str(exc)
                    ):
                        return LLMResponse(
                            content=error.get("failed_generation") or "", provider=provider.name, model=model
                        )
                    raise
                except _SKIP_PROVIDER as exc:
                    failures.append(f"{provider.name}: {type(exc).__name__}")
                    log.error(
                        "LLM provider %s unusable (%s); trying next provider",
                        provider.name,
                        type(exc).__name__,
                    )
                    break
                content = resp.choices[0].message.content or ""
                usage = resp.usage
                self._record(
                    f"{provider.name}:{model}",
                    getattr(usage, "prompt_tokens", None),
                    getattr(usage, "completion_tokens", None),
                )
                return LLMResponse(
                    content=content,
                    provider=provider.name,
                    model=model,
                    prompt_tokens=getattr(usage, "prompt_tokens", None),
                    completion_tokens=getattr(usage, "completion_tokens", None),
                    latency_ms=int((time.monotonic() - started) * 1000),
                )
        if longest_wait is not None:
            minutes = max(1, round(longest_wait / 60))
            raise UpstreamServiceError(
                f"The language model's usage limit has been reached. Please try again in about {minutes} "
                f"minute{'s' if minutes != 1 else ''} (adding a fallback provider key avoids this).",
                details={"attempts": failures, "retry_after_seconds": round(longest_wait)},
            )
        raise UpstreamServiceError(
            "The language model service is unavailable right now. Please try again shortly.",
            details={"attempts": failures},
        )

    def complete_json(
        self,
        messages: list[dict[str, str]],
        schema: type[T],
        *,
        role: ModelRole = "main",
    ) -> tuple[T, LLMResponse]:
        """Ask for a JSON object and validate it into `schema` (one repair attempt)."""
        convo = list(messages)
        last_error = ""
        for _ in range(2):
            resp = self.complete(convo, role=role, json_mode=True)
            try:
                return schema.model_validate(json.loads(resp.content)), resp
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = str(exc)[:500]
                log.warning("LLM returned invalid JSON for %s: %s", schema.__name__, last_error)
                convo = [
                    *messages,
                    {"role": "assistant", "content": resp.content[:2000]},
                    {
                        "role": "user",
                        "content": f"That was not valid JSON for the required format: {last_error}. "
                        "Reply again with only the corrected JSON object.",
                    },
                ]
        raise UpstreamServiceError(
            "The language model returned an unreadable response.", details={"error": last_error}
        )
