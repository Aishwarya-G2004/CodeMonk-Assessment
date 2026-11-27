"""Upload, list, inspect, download and delete files."""

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, UploadFile, status
from fastapi.responses import Response

from app.api.deps import DbSession, SettingsDep
from app.core.errors import AppError, FileTooLargeError
from app.schemas.files import FileOut, UploadItemResult, UploadResponse, file_out
from app.services.ingestion import files as file_service
from app.services.ingestion.pipeline import IngestionService
from app.services.storage.local import get_storage

router = APIRouter(prefix="/files", tags=["files"])

_MEDIA_TYPES = {
    "csv": "text/csv",
    "txt": "text/plain",
    "md": "text/markdown",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


async def _read_limited(upload: UploadFile, max_bytes: int) -> bytes:
    """Read at most max_bytes + 1 so an oversized upload is rejected without buffering all of it."""
    data = await upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise FileTooLargeError(
            f"'{upload.filename}' exceeds the {max_bytes // 1_048_576} MB limit.",
            details={"filename": upload.filename, "max_bytes": max_bytes},
        )
    return data


@router.post("", response_model=UploadResponse, status_code=status.HTTP_200_OK)
async def upload_files(
    files: Annotated[list[UploadFile], File(description="CSV, PDF, DOCX or TXT files")],
    session: DbSession,
    settings: SettingsDep,
) -> UploadResponse:
    service = IngestionService(session, get_storage(), settings)
    max_bytes = settings.max_upload_mb * 1024 * 1024
    results: list[UploadItemResult] = []
    for upload in files:
        name = upload.filename or "unnamed"
        try:
            data = await _read_limited(upload, max_bytes)
            res = service.ingest(upload.filename, data, upload.content_type)
        except AppError as exc:  # validation problems: report per file, keep going
            results.append(UploadItemResult(filename=name, outcome="rejected", message=exc.message))
            continue
        rels = file_service.relationships_by_table(session) if res.file.data_table else {}
        out = file_out(
            res.file, relationships=rels.get(res.file.data_table.id) if res.file.data_table else None
        )
        if res.file.status == "failed":
            results.append(
                UploadItemResult(filename=name, outcome="failed", message=res.file.error, file=out)
            )
        elif res.duplicate:
            results.append(
                UploadItemResult(
                    filename=name,
                    outcome="duplicate",
                    message=f"Identical content was already uploaded as '{res.file.original_filename}'.",
                    file=out,
                )
            )
        else:
            msg = f"Replaced existing table '{res.replaced_tables[0]}'." if res.replaced_tables else None
            results.append(
                UploadItemResult(
                    filename=name,
                    outcome="ingested",
                    message=msg,
                    replaced_tables=res.replaced_tables,
                    file=out,
                )
            )
    return UploadResponse(results=results)


@router.get("", response_model=list[FileOut])
def list_files(session: DbSession) -> list[FileOut]:
    rels = file_service.relationships_by_table(session)
    return [
        file_out(f, relationships=rels.get(f.data_table.id) if f.data_table else None)
        for f in file_service.list_files(session)
    ]


@router.get("/{file_id}", response_model=FileOut)
def get_file(file_id: uuid.UUID, session: DbSession) -> FileOut:
    f = file_service.get_file(session, file_id)
    rels = file_service.relationships_by_table(session)
    return file_out(f, relationships=rels.get(f.data_table.id) if f.data_table else None)


@router.get("/{file_id}/download")
def download_file(file_id: uuid.UUID, session: DbSession) -> Response:
    f = file_service.get_file(session, file_id)
    data = get_storage().read(f.storage_key)
    return Response(
        content=data,
        media_type=_MEDIA_TYPES.get(f.kind, "application/octet-stream"),
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(f.original_filename, safe='')}"},
    )


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(file_id: uuid.UUID, session: DbSession) -> Response:
    file_service.delete_file(session, get_storage(), file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
