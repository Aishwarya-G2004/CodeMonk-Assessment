"""Sentence-Transformers embeddings (local, free, no rate limits; model set by EMBEDDING_MODEL).

The model is loaded once per process, lazily, and can be warmed in a background thread at startup
so the first question does not pay the ~30-60 s cold import of PyTorch. Vectors are L2-normalised,
so cosine distance in pgvector is 1 - dot product.
"""

import logging
import threading
from functools import lru_cache

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)


class EmbeddingDimensionError(RuntimeError):
    pass


class EmbeddingService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model = None
        self._lock = threading.Lock()

    @property
    def model(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer  # heavy import, deferred

                    log.info("Loading embedding model %s", self.settings.embedding_model)
                    model = SentenceTransformer(
                        self.settings.embedding_model, device=self.settings.embedding_device
                    )
                    # Renamed in sentence-transformers 5.x; keep working on older versions too.
                    get_dim = (
                        getattr(model, "get_embedding_dimension", None)
                        or model.get_sentence_embedding_dimension
                    )
                    dim = get_dim()
                    if dim != self.settings.embedding_dim:
                        raise EmbeddingDimensionError(
                            f"{self.settings.embedding_model} produces {dim}-d vectors but EMBEDDING_DIM is "
                            f"{self.settings.embedding_dim}; the database column must match "
                            "(re-run migrations)."
                        )
                    self._model = model
        return self._model

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self.model.encode(
            texts,
            batch_size=self.settings.embedding_batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [v.tolist() for v in vectors]

    def embed_query(self, text: str) -> list[float]:
        query = f"{self.settings.embedding_query_prefix}{text}"
        return self.model.encode([query], normalize_embeddings=True, show_progress_bar=False)[0].tolist()

    def warm_in_background(self) -> threading.Thread:
        def _load() -> None:
            try:
                _ = self.model
                log.info("Embedding model ready")
            except Exception:  # surfaced again on first real use
                log.exception("Embedding model failed to load")

        thread = threading.Thread(target=_load, name="embedding-warmup", daemon=True)
        thread.start()
        return thread


@lru_cache
def get_embedding_service() -> EmbeddingService:
    return EmbeddingService(get_settings())


def chunk_embedding_text(title: str, chunk_text: str) -> str:
    """What gets embedded for a chunk: the document title gives sections their context
    (e.g. "1. Return Window" belongs to a return policy, not a warranty)."""
    return f"{title}\n{chunk_text}"
