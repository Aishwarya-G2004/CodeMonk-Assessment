"""Test doubles shared by several test modules."""

import hashlib
import json
import math
import re

from app.core.config import get_settings
from app.services.llm.client import LLMResponse

_WORD = re.compile(r"[a-z0-9]+")


class FakeEmbedder:
    """Deterministic bag-of-words hashing embedder: fast, no model download, and texts that share
    words are close, so retrieval tests stay meaningful."""

    def __init__(self, dim: int | None = None) -> None:
        self.dim = dim or get_settings().embedding_dim

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for word in _WORD.findall(text.lower()):
            h = int(hashlib.md5(word.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class ScriptedLLM:
    """Returns pre-written JSON replies in order and records the prompts it received."""

    def __init__(self, *replies: dict) -> None:
        self.replies = list(replies)
        self.prompts: list[list[dict]] = []

    def complete_json(self, messages, schema, role="main"):
        self.prompts.append(messages)
        reply = self.replies.pop(0)
        return schema.model_validate(reply), LLMResponse(json.dumps(reply), "fake", "fake-model")
