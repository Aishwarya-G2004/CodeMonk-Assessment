"""Empty the app: delete every uploaded file, CSV table, document and chat (for a clean demo/video).

Usage (from backend/):  python -m scripts.reset_app --yes
Uses DATABASE_URL / STORAGE_LOCAL_DIR from .env. The schema and migrations are kept.
"""

import argparse
import shutil
import sys

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.db.session import get_engine

APP_TABLES = [
    "chat_messages",
    "chat_sessions",
    "document_chunks",
    "documents",
    "table_relationships",
    "data_tables",
    "files",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--yes", action="store_true", help="confirm deleting all data")
    args = parser.parse_args()
    settings = get_settings()
    db = make_url(settings.database_url).database
    if not args.yes:
        print(
            f"This deletes ALL files, tables, documents and chats in database '{db}' and "
            f"{settings.storage_local_dir}. Re-run with --yes to confirm."
        )
        return 1

    schema, reader = settings.uploaded_tables_schema, settings.sql_reader_role
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(APP_TABLES)} CASCADE"))
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO "{reader}"'))
    storage = settings.storage_local_dir
    if storage.exists():
        for child in storage.iterdir():
            if child.name == ".gitkeep":
                continue
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    print(f"Reset complete: database '{db}' and {storage} are empty.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
