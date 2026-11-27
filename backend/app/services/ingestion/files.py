"""Queries and deletion for uploaded files (used by the API and scripts)."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import NotFoundError
from app.models import DataTable, Document, File, TableRelationship
from app.schemas.files import RelationshipOut
from app.services.csv_processing.loader import drop_physical_table
from app.services.csv_processing.relationships import refresh_relationships
from app.services.storage.local import LocalFileStorage


def list_files(session: Session) -> list[File]:
    return list(
        session.scalars(
            select(File)
            .options(selectinload(File.data_table), selectinload(File.document).selectinload(Document.chunks))
            .order_by(File.created_at)
        )
    )


def get_file(session: Session, file_id: uuid.UUID) -> File:
    file = session.get(File, file_id)
    if file is None:
        raise NotFoundError("File not found.", details={"file_id": str(file_id)})
    return file


def relationships_by_table(session: Session) -> dict[uuid.UUID, list[RelationshipOut]]:
    names = {t.id: t.name for t in session.scalars(select(DataTable))}
    out: dict[uuid.UUID, list[RelationshipOut]] = {}
    for r in session.scalars(select(TableRelationship)):
        out.setdefault(r.child_table_id, []).append(
            RelationshipOut(
                column=r.child_column,
                references_table=names[r.parent_table_id],
                references_column=r.parent_column,
                match_ratio=r.match_ratio,
            )
        )
    return out


def delete_file(session: Session, storage: LocalFileStorage, file_id: uuid.UUID) -> None:
    file = get_file(session, file_id)
    key = file.storage_key
    if file.data_table is not None:
        drop_physical_table(session, file.data_table.physical_name)
    session.delete(file)
    session.flush()
    refresh_relationships(session)
    session.commit()
    storage.delete(key)
