"""The upload pipeline: validate -> dedupe -> store original -> process -> mark ready/failed.

Processing runs in one database transaction (Postgres DDL is transactional), so a failure leaves
no half-created table, document or chunk behind; the file row is then recorded as `failed` with a
readable error, and the stored original is kept for inspection.
"""

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.models import File
from app.services.csv_processing.loader import load_csv
from app.services.documents.processor import Embedder, process_document
from app.services.ingestion.validators import validate_upload
from app.services.storage.local import LocalFileStorage

log = logging.getLogger(__name__)


@dataclass
class IngestResult:
    file: File
    duplicate: bool = False  # identical content was already ingested
    replaced_tables: list[str] = field(default_factory=list)


class IngestionService:
    def __init__(
        self,
        session: Session,
        storage: LocalFileStorage,
        settings: Settings,
        embedder: Embedder | None = None,
    ) -> None:
        self.session = session
        self.storage = storage
        self.settings = settings
        self.embedder = embedder  # None = the shared Sentence-Transformers model

    def ingest(self, raw_filename: str | None, data: bytes, content_type: str | None = None) -> IngestResult:
        upload = validate_upload(
            raw_filename,
            data,
            allowed=self.settings.allowed_extensions,
            max_bytes=self.settings.max_upload_mb * 1024 * 1024,
        )
        sha = hashlib.sha256(data).hexdigest()

        existing = self.session.scalar(select(File).where(File.sha256 == sha))
        if existing is not None:
            if existing.status != "failed":
                return IngestResult(file=existing, duplicate=True)
            # A previous attempt failed (e.g. a bug since fixed): retry from scratch.
            self.session.delete(existing)
            self.session.commit()

        key = self.storage.key_for(sha, upload.extension)
        self.storage.save(key, data)
        file = File(
            original_filename=upload.filename,
            kind=upload.kind,
            content_type=(content_type or "")[:128] or None,
            size_bytes=len(data),
            sha256=sha,
            storage_key=key,
            status="processing",
        )
        self.session.add(file)
        try:
            self.session.commit()
        except IntegrityError:  # the same content was uploaded concurrently
            self.session.rollback()
            return IngestResult(
                file=self.session.scalars(select(File).where(File.sha256 == sha)).one(), duplicate=True
            )

        replaced: list[str] = []
        orphaned: list[str] = []
        try:
            if upload.kind == "csv":
                result = load_csv(self.session, file, data)
                replaced, orphaned = result.replaced_tables, result.orphaned_storage_keys
            else:
                process_document(self.session, file, data, self.embedder)
            file.status = "ready"
            file.error = None
            file.processed_at = datetime.now(UTC)
            self.session.commit()
        except Exception as exc:
            self.session.rollback()
            message = (
                exc.message if isinstance(exc, AppError) else "Processing failed due to an internal error."
            )
            if not isinstance(exc, AppError):
                log.exception("Ingestion of %s (%s) failed", upload.filename, file.id)
            failed = self.session.get(File, file.id)
            assert failed is not None
            failed.status = "failed"
            failed.error = message
            self.session.commit()
            return IngestResult(file=failed)

        for old_key in orphaned:
            if old_key != key:
                self.storage.delete(old_key)
        self.session.refresh(file)
        return IngestResult(file=file, replaced_tables=replaced)
