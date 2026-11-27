"""Shared pytest fixtures.

Database tests use a dedicated `<dbname>_test` database (created on demand and migrated with
Alembic), so they never touch development data. They are skipped if Postgres is unreachable.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

# Tests never warm the real embedding model in the background.
os.environ.setdefault("EMBEDDING_WARMUP", "false")

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
SAMPLE_BUNDLE = REPO_ROOT / "assignment" / "VoltKart_Sample_Bundle"

APP_TABLES = [
    "chat_messages",
    "chat_sessions",
    "document_chunks",
    "documents",
    "table_relationships",
    "data_tables",
    "files",
]


def pytest_collection_modifyitems(config, items):
    """Tests marked `llm` call the real provider (slow, rate-limited): opt in with RUN_LLM_TESTS=1."""
    if os.environ.get("RUN_LLM_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="real LLM test; set RUN_LLM_TESTS=1 to run")
    for item in items:
        if "llm" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def sample_bundle() -> Path:
    assert SAMPLE_BUNDLE.is_dir(), f"Sample bundle missing at {SAMPLE_BUNDLE}"
    return SAMPLE_BUNDLE


@pytest.fixture()
def client() -> TestClient:
    from app.main import create_app

    return TestClient(create_app())


def _clear_caches() -> None:
    from app.core import config
    from app.db import session

    # Close pooled connections before forgetting the engines, so none leak between configurations.
    for getter in (session.get_engine, session.get_readonly_engine):
        if getter.cache_info().currsize:
            getter().dispose()
    config.get_settings.cache_clear()
    for fn in (session.get_engine, session.get_readonly_engine, session._session_factory):
        fn.cache_clear()


@pytest.fixture(scope="session")
def test_database_url() -> Iterator[str]:
    """Create (if needed) and migrate the test database; point the app at it for the session."""
    from alembic.config import Config

    from alembic import command
    from app.core.config import get_settings

    dev_url = make_url(get_settings().database_url)
    test_url = dev_url.set(database=f"{dev_url.database}_test")
    admin = create_engine(dev_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": test_url.database}
            ).scalar()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{test_url.database}"'))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL not reachable ({exc.__class__.__name__}); start it with docker compose")
    finally:
        admin.dispose()

    url_str = test_url.render_as_string(hide_password=False)
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url_str
    _clear_caches()

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.downgrade(cfg, "base")  # start every test session from a clean schema
    command.upgrade(cfg, "head")
    yield url_str

    if previous is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = previous
    _clear_caches()


def reset_app_data() -> None:
    """Empty all app tables and drop every table created from uploaded CSVs."""
    from app.core.config import get_settings
    from app.db.session import get_engine

    schema = get_settings().uploaded_tables_schema
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(APP_TABLES)} CASCADE"))
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))


@pytest.fixture()
def storage_dir(tmp_path, monkeypatch) -> Iterator[Path]:
    """Point original-file storage at a fresh temporary folder for one test."""
    from app.core import config

    path = tmp_path / "storage"
    monkeypatch.setenv("STORAGE_LOCAL_DIR", str(path))
    config.get_settings.cache_clear()
    yield path
    monkeypatch.undo()
    config.get_settings.cache_clear()


@pytest.fixture()
def db_session(test_database_url: str, storage_dir: Path):
    """A session on the test DB with isolated storage; all data is removed after each test."""
    from app.db.session import _session_factory

    session = _session_factory()()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_app_data()


@pytest.fixture()
def ingestion(db_session):
    """An IngestionService bound to the test session and temporary storage, using the fast fake
    embedder (tests that need real semantic search build their own with the real model)."""
    from app.core.config import get_settings
    from app.services.ingestion.pipeline import IngestionService
    from app.services.storage.local import get_storage
    from tests.fakes import FakeEmbedder

    return IngestionService(db_session, get_storage(), get_settings(), embedder=FakeEmbedder())
