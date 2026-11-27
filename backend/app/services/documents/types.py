"""Format-independent intermediate representation of an extracted document."""

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

BlockKind = Literal["title", "heading", "paragraph", "list_item", "table"]


@dataclass
class Block:
    text: str
    kind: BlockKind
    page: int | None = None  # 1-based PDF page; None for DOCX/TXT (no fixed pagination)
    level: int = 1  # heading level (1 = top)


@dataclass
class ExtractedDocument:
    blocks: list[Block]
    page_count: int | None = None
    embedded_title: str | None = None  # e.g. PDF metadata title

    @property
    def text(self) -> str:
        return "\n".join(b.text for b in self.blocks)


@dataclass
class DocumentMetadata:
    title: str
    family_key: str
    document_date: date | None
    date_label: str | None
    date_source: str | None  # "body" | "filename"
    version_label: str | None
    supersedes: str | None
    notes: dict = field(default_factory=dict)  # e.g. filename/body date disagreement


@dataclass
class ChunkDraft:
    text: str
    section: str | None
    page: int | None
    char_start: int
    char_end: int
