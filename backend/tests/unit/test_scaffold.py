"""Phase 1 smoke tests: app boots without a database, settings parse, sample bundle is intact."""

from app.core.config import Settings


def test_liveness_does_not_need_database(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_readiness_reports_degraded_without_database(client, monkeypatch):
    # Point at a port nothing listens on: readiness must answer 503, not crash.
    from tests.conftest import _clear_caches

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://x:y@127.0.0.1:1/none?connect_timeout=1")
    _clear_caches()
    try:
        resp = client.get("/health/ready")
        assert resp.status_code == 503
        assert resp.json()["database"]["connected"] is False
    finally:
        monkeypatch.undo()
        _clear_caches()


def test_settings_parse_comma_separated_lists(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test")
    s = Settings(_env_file=None)
    assert s.cors_origins == ["http://a.test", "http://b.test"]


def test_settings_secret_is_masked(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_not_a_real_key")
    s = Settings(_env_file=None)
    assert "gsk_not_a_real_key" not in repr(s)
    assert "gsk_not_a_real_key" not in repr(s.llm_providers)
    assert s.llm_configured


def _clear_llm_env(monkeypatch):
    for var in (
        "GROQ_API_KEY",
        "GEMINI_API_KEY",
        "LLM_PRIMARY_PROVIDER",
        "LLM_FALLBACK_PROVIDER",
        "GROQ_BACKUP_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)


def test_llm_providers_order_primary_then_fallback(monkeypatch):
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    s = Settings(_env_file=None)
    assert [p.name for p in s.llm_providers] == ["groq", "groq", "gemini"]
    groq, groq_backup, gemini = s.llm_providers
    assert groq.base_url.startswith("https://api.groq.com")
    assert (groq.model, groq_backup.model) == ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
    assert groq_backup.label == "groq:openai/gpt-oss-20b" and groq_backup.api_key == groq.api_key
    assert groq.router_model != groq.model  # Groq routes on a smaller model by default
    assert gemini.router_model == gemini.model  # falls back to the main model when unset


def test_llm_provider_without_key_is_skipped(monkeypatch):
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    monkeypatch.setenv("GROQ_API_KEY", "   ")  # blank counts as missing
    s = Settings(_env_file=None)
    assert [p.name for p in s.llm_providers] == ["gemini"]
    assert s.llm_configured


def test_llm_fallback_can_be_disabled_or_swapped(monkeypatch):
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    monkeypatch.setenv("LLM_FALLBACK_PROVIDER", "none")
    assert [p.label for p in Settings(_env_file=None).llm_providers] == [
        "groq:openai/gpt-oss-120b",
        "groq:openai/gpt-oss-20b",
    ]  # backup model is not a second provider
    monkeypatch.setenv("GROQ_BACKUP_MODEL", "")
    assert [p.name for p in Settings(_env_file=None).llm_providers] == ["groq"]
    monkeypatch.setenv("LLM_PRIMARY_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_FALLBACK_PROVIDER", "groq")
    assert [p.name for p in Settings(_env_file=None).llm_providers] == ["gemini", "groq"]


def test_no_llm_keys_means_not_configured(monkeypatch):
    _clear_llm_env(monkeypatch)
    s = Settings(_env_file=None)
    assert s.llm_providers == [] and not s.llm_configured


def test_sample_bundle_complete(sample_bundle):
    tables = sorted(p.name for p in (sample_bundle / "tables").glob("*.csv"))
    docs = sorted(p.name for p in (sample_bundle / "documents").iterdir())
    assert tables == [
        "customers.csv",
        "order_items.csv",
        "orders.csv",
        "products.csv",
        "returns.csv",
        "stores.csv",
    ]
    assert len(docs) == 8
    assert (sample_bundle / "DATA_DICTIONARY.md").is_file()
