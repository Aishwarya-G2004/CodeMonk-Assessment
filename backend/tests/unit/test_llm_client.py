"""LLM client behaviour with a fake OpenAI client: retries, failover, JSON repair (no network)."""

import json
from types import SimpleNamespace

import httpx
import openai
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.core.errors import UpstreamServiceError
from app.services.llm.client import LLMClient, rate_limit_delay


def _settings(**env) -> Settings:
    base = {
        "groq_api_key": "k1",
        "groq_backup_model": "",
        "gemini_api_key": "k2",
        "llm_max_retries": 3,
        "llm_rate_limit_max_wait_seconds": 5,
    }
    return Settings(_env_file=None, **(base | env))


def _response(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
    )


def _http_error(cls, status: int, headers: dict | None = None, body=None):
    req = httpx.Request("POST", "https://x/chat/completions")
    resp = httpx.Response(status, headers=headers or {}, request=req)
    return cls(message=f"HTTP {status}", response=resp, body=body)


class FakeProvider:
    """Plays a script of outcomes: an Exception instance is raised, a str is returned as content."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return _response(item)


def _client(settings, groq_script, gemini_script=()):
    client = LLMClient(settings, backoff_base=0)
    fakes = {"groq": FakeProvider(groq_script), "gemini": FakeProvider(gemini_script)}
    client._clients = fakes  # bypass real OpenAI clients
    return client, fakes


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    sleeps = []
    monkeypatch.setattr("app.services.llm.client.time.sleep", lambda s: sleeps.append(s))
    return sleeps


def test_retries_transient_error_then_succeeds(_no_sleep):
    client, fakes = _client(_settings(), [_http_error(openai.InternalServerError, 503), "hello"])
    resp = client.complete([{"role": "user", "content": "hi"}])
    assert (resp.content, resp.provider) == ("hello", "groq")
    assert len(fakes["groq"].calls) == 2 and not fakes["gemini"].calls


def test_rate_limit_waits_as_asked(_no_sleep):
    err = _http_error(openai.RateLimitError, 429, {"retry-after": "2"})
    client, _ = _client(_settings(), [err, "ok"])
    assert client.complete([{"role": "user", "content": "x"}]).content == "ok"
    assert _no_sleep == [2.5]


def test_long_rate_limit_switches_to_fallback_provider(_no_sleep):
    err = _http_error(openai.RateLimitError, 429, {"x-ratelimit-reset-tokens": "1m30s"})
    client, fakes = _client(_settings(), [err], ["from gemini"])
    resp = client.complete([{"role": "user", "content": "x"}])
    assert (resp.content, resp.provider) == ("from gemini", "gemini")
    assert _no_sleep == []  # did not wait 90s


def test_bad_key_skips_to_next_provider():
    client, _ = _client(_settings(), [_http_error(openai.AuthenticationError, 401)], ["ok"])
    assert client.complete([{"role": "user", "content": "x"}]).provider == "gemini"


def test_all_providers_failing_raises_friendly_error():
    timeouts = [openai.APITimeoutError(request=httpx.Request("POST", "https://x"))] * 3
    client, _ = _client(_settings(), timeouts, list(timeouts))
    with pytest.raises(UpstreamServiceError, match="unavailable"):
        client.complete([{"role": "user", "content": "x"}])


def test_no_keys_configured():
    client = LLMClient(Settings(_env_file=None, groq_api_key="", gemini_api_key=""))
    with pytest.raises(UpstreamServiceError, match="No LLM provider"):
        client.complete([{"role": "user", "content": "x"}])


def test_router_role_uses_router_model_and_reasoning_effort_is_sent():
    client, fakes = _client(_settings(groq_router_model="small", groq_reasoning_effort="low"), ["ok"])
    client.complete([{"role": "user", "content": "x"}], role="router")
    call = fakes["groq"].calls[0]
    assert call["model"] == "small" and call["reasoning_effort"] == "low"


class Plan(BaseModel):
    sql: str


def test_complete_json_repairs_invalid_reply():
    client, fakes = _client(_settings(), ["not json at all", json.dumps({"sql": "SELECT 1"})])
    plan, _ = client.complete_json([{"role": "user", "content": "q"}], Plan)
    assert plan.sql == "SELECT 1"
    repair_prompt = fakes["groq"].calls[1]["messages"][-1]["content"]
    assert "not valid JSON" in repair_prompt
    assert fakes["groq"].calls[0]["response_format"] == {"type": "json_object"}


def test_groq_json_validate_failed_is_repaired_not_fatal():
    err = _http_error(
        openai.BadRequestError,
        400,
        body={"error": {"code": "json_validate_failed", "failed_generation": "{sql: oops"}},
    )
    err.message = "json_validate_failed"
    client, _ = _client(_settings(), [err, json.dumps({"sql": "SELECT 2"})])
    plan, _ = client.complete_json([{"role": "user", "content": "q"}], Plan)
    assert plan.sql == "SELECT 2"


def test_other_bad_requests_are_raised():
    err = _http_error(openai.BadRequestError, 400, body={"error": {"message": "context too long"}})
    client, _ = _client(_settings(), [err])
    with pytest.raises(openai.BadRequestError):
        client.complete([{"role": "user", "content": "x"}])


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"retry-after": "7"}, 7.0),
        ({"x-ratelimit-reset-tokens": "27.51s"}, 27.51),
        ({"x-ratelimit-reset-tokens": "1m26.4s", "x-ratelimit-reset-requests": "577ms"}, 0.577),
        ({}, None),
    ],
)
def test_rate_limit_delay_parsing(headers, expected):
    err = _http_error(openai.RateLimitError, 429, headers)
    got = rate_limit_delay(err)
    assert got == pytest.approx(expected) if expected is not None else got is None


def test_long_rate_limit_without_fallback_fails_fast_with_wait_time(_no_sleep):
    err = _http_error(openai.RateLimitError, 429, {"retry-after": "600"})
    client, fakes = _client(_settings(gemini_api_key=""), [err])
    with pytest.raises(UpstreamServiceError, match="usage limit has been reached.*about 10 minutes"):
        client.complete([{"role": "user", "content": "x"}])
    assert _no_sleep == [] and len(fakes["groq"].calls) == 1  # no pointless waiting or retrying


def test_backup_model_on_same_provider_is_tried_before_next_provider():
    """Groq 120b exhausted -> Groq 20b (own quota, same key) -> only then Gemini."""
    settings = _settings(groq_backup_model="small-backup")
    client = LLMClient(settings, backoff_base=0)
    calls = []

    def create(**kw):
        calls.append(kw["model"])
        if kw["model"] == settings.groq_model:
            raise _http_error(openai.RateLimitError, 429, {"retry-after": "900"})
        return _response("from backup")

    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    client._clients = {"groq": fake, "gemini": FakeProvider([])}
    resp = client.complete([{"role": "user", "content": "x"}])
    assert (resp.content, resp.model) == ("from backup", "small-backup")
    assert calls == [settings.groq_model, "small-backup"]
    assert client.usage["calls"] == 1 and client.usage["models"] == ["groq:small-backup"]
