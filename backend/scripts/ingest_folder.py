"""Ingest every supported file in a folder (recursively) through the same pipeline as the API.

Usage (from backend/):
    python -m scripts.ingest_folder ../assignment/VoltKart_Sample_Bundle
"""

import argparse
import sys
from pathlib import Path

from app.core.config import get_settings
from app.db.session import _session_factory
from app.services.ingestion.pipeline import IngestionService
from app.services.storage.local import get_storage


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()

    settings = get_settings()
    allowed = {e.lower() for e in settings.allowed_extensions}
    paths = sorted(p for p in args.folder.rglob("*") if p.is_file() and p.suffix.lower() in allowed)
    if not paths:
        print(f"No supported files under {args.folder}")
        return 1

    failures = 0
    with _session_factory()() as session:
        service = IngestionService(session, get_storage(), settings)
        for path in paths:
            res = service.ingest(path.name, path.read_bytes())
            f = res.file
            state = "duplicate" if res.duplicate else f.status
            detail = ""
            if f.data_table:
                detail = (
                    f"table={f.data_table.name} rows={f.data_table.row_count} pk={f.data_table.primary_key}"
                )
            elif f.document:
                d = f.document
                detail = (
                    f"family='{d.family_key}' date={d.document_date} ({d.date_label}) "
                    f"version={d.version_label} chunks={len(d.chunks)}"
                )
            elif f.error:
                detail = f.error
            print(f"{state:<10} {path.name:<45} {detail}")
            failures += f.status == "failed"
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
