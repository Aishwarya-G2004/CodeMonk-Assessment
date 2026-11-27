"""Uploaded files (one row per distinct file content)."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, CheckConstraint, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import Timestamps, UUIDPrimaryKey

if TYPE_CHECKING:
    from app.models.data_table import DataTable
    from app.models.document import Document

FILE_KINDS = ("csv", "pdf", "docx", "txt", "md")
FILE_STATUSES = ("pending", "processing", "ready", "failed")


class File(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint(f"kind IN {FILE_KINDS}", name="kind_valid"),
        CheckConstraint(f"status IN {FILE_STATUSES}", name="status_valid"),
    )

    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(128))
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # SHA-256 of the bytes: re-uploading identical content is detected instead of duplicated.
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    error: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    data_table: Mapped["DataTable | None"] = relationship(
        back_populates="file", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )
    document: Mapped["Document | None"] = relationship(
        back_populates="file", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )
