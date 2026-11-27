"""API models for uploaded files."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.models import File


class RelationshipOut(BaseModel):
    column: str
    references_table: str
    references_column: str
    match_ratio: float


class TableInfo(BaseModel):
    name: str
    row_count: int
    primary_key: str | None
    columns: list[dict[str, Any]]
    relationships: list[RelationshipOut] = []


class DocumentInfo(BaseModel):
    title: str
    family_key: str
    document_date: date | None
    date_label: str | None
    date_source: str | None
    version_label: str | None
    supersedes: str | None
    page_count: int | None
    chunk_count: int
    sections: list[str] = []


class FileOut(BaseModel):
    id: uuid.UUID
    original_filename: str
    kind: str
    size_bytes: int
    status: str
    error: str | None
    created_at: datetime
    processed_at: datetime | None
    table: TableInfo | None = None
    document: DocumentInfo | None = None


class UploadItemResult(BaseModel):
    filename: str
    outcome: Literal["ingested", "duplicate", "failed", "rejected"]
    message: str | None = None
    replaced_tables: list[str] = []
    file: FileOut | None = None


class UploadResponse(BaseModel):
    results: list[UploadItemResult]


def file_out(file: File, *, relationships: list[RelationshipOut] | None = None) -> FileOut:
    # Explicit fields: letting pydantic read ORM attributes would try to coerce the related
    # Document/DataTable objects into the summary models below.
    out = FileOut(
        id=file.id,
        original_filename=file.original_filename,
        kind=file.kind,
        size_bytes=file.size_bytes,
        status=file.status,
        error=file.error,
        created_at=file.created_at,
        processed_at=file.processed_at,
    )
    if file.data_table is not None:
        t = file.data_table
        out.table = TableInfo(
            name=t.name,
            row_count=t.row_count,
            primary_key=t.primary_key,
            columns=t.columns,
            relationships=relationships or [],
        )
    if file.document is not None:
        d = file.document
        out.document = DocumentInfo(
            title=d.title,
            family_key=d.family_key,
            document_date=d.document_date,
            date_label=d.date_label,
            date_source=d.date_source,
            version_label=d.version_label,
            supersedes=d.supersedes,
            page_count=d.page_count,
            chunk_count=len(d.chunks),
            sections=d.extra.get("sections", []),
        )
    return out
