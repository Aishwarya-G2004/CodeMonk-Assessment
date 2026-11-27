"""Document title, date, version and family detection.

- Date: read from the body ("Document Date", "Effective Date", "Issue Date", ...) in several
  formats; the date in the file name is only a fallback, and a disagreement is recorded.
- Family: a normalized title with dates, versions and revision words removed, so all versions of
  one document share a key regardless of format, capitalization or file name.
"""

import re
from datetime import date
from pathlib import PurePath

from app.services.documents.types import Block, DocumentMetadata, ExtractedDocument

_MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        start=1,
    )
}
_MONTHS.update({k[:3]: v for k, v in list(_MONTHS.items())})
_MONTHS["sept"] = 9

_DATE_LABEL = re.compile(
    r"^\s*(?P<label>(?:document|effective|issue|issued|publication|published|revision|revised|release|"
    r"last\s+updated|policy|valid\s+from)?\s*(?:date|from|on)?)\s*[:\-]\s*(?P<value>.+)$",
    re.IGNORECASE,
)
_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DMY = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})\b")
_MDY = re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b")
_FILENAME_DATE = re.compile(r"(\d{4})[-_.](\d{2})[-_.](\d{2})")
_VERSION = re.compile(r"^\s*version\s*[:\-]?\s*(v?\d+(?:\.\d+)*[a-z]?)\b", re.IGNORECASE)
_SUPERSEDES = re.compile(r"^\s*supersedes\s*[:\-]?\s*(?:version\s*)?(v?[\w.\-]+)", re.IGNORECASE)

_FAMILY_STOPWORDS = {
    "revised",
    "revision",
    "draft",
    "final",
    "updated",
    "update",
    "copy",
    "new",
    "the",
    "and",
}
HEADER_SCAN_BLOCKS = 12  # labels like "Document Date" live near the top


def parse_date(text: str) -> date | None:
    """First valid date in text: ISO (2025-09-01), '1 April 2024', 'April 1, 2024'.

    Numeric day/month forms (01/04/2024) are deliberately not guessed: they are ambiguous.
    """
    for m in _ISO.finditer(text):
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            pass
    for m in _DMY.finditer(text):
        month = _MONTHS.get(m[2].lower())
        if month:
            try:
                return date(int(m[3]), month, int(m[1]))
            except ValueError:
                pass
    for m in _MDY.finditer(text):
        month = _MONTHS.get(m[1].lower())
        if month:
            try:
                return date(int(m[3]), month, int(m[2]))
            except ValueError:
                pass
    return None


def _labelled_date(blocks: list[Block]) -> tuple[date, str] | None:
    """A date on a line labelled as the document's date, searching the header first."""
    ordered = blocks[:HEADER_SCAN_BLOCKS] + blocks[HEADER_SCAN_BLOCKS:]
    for block in ordered:
        if block.kind not in ("paragraph", "list_item", "title", "heading"):
            continue
        line = block.text.lstrip("- ").strip()
        m = _DATE_LABEL.match(line)
        if not m:
            continue
        label = re.sub(r"\s+", " ", m["label"]).strip()
        if "date" not in label.lower() and not label.lower().startswith(("effective", "valid")):
            continue  # e.g. "Application deadline:" is not the document date
        d = parse_date(m["value"])
        if d:
            return d, label.title()
    return None


def family_key_for(title: str) -> str:
    text = title.lower()
    text = _ISO.sub(" ", text)
    text = re.sub(r"\b\d{1,2}(?:st|nd|rd|th)?\s+[a-z]{3,9}\s+\d{4}\b", " ", text)
    text = re.sub(r"\b(?:" + "|".join(_MONTHS) + r")\b", " ", text)
    text = re.sub(r"\b(?:19|20)\d{2}\b", " ", text)
    text = re.sub(r"\bv(?:ersion)?\s*\d+(?:\.\d+)*\b", " ", text)
    words = [w for w in re.split(r"[^a-z0-9]+", text) if w and w not in _FAMILY_STOPWORDS]
    return " ".join(words)[:255] or "untitled"


def _title_from_filename(filename: str) -> str:
    stem = PurePath(filename).stem
    stem = _FILENAME_DATE.sub(" ", stem)
    return re.sub(r"[_\-]+", " ", stem).strip() or filename


def extract_metadata(doc: ExtractedDocument, filename: str) -> DocumentMetadata:
    blocks = doc.blocks
    title_block = next((b for b in blocks if b.kind == "title"), None)
    first_heading = next((b for b in blocks if b.kind == "heading"), None)
    title = (
        (title_block.text if title_block else None)
        or doc.embedded_title
        or (first_heading.text if first_heading else None)
        or _title_from_filename(filename)
    ).strip()

    notes: dict = {}
    fm = _FILENAME_DATE.search(filename)
    filename_date = None
    if fm:
        try:
            filename_date = date(int(fm[1]), int(fm[2]), int(fm[3]))
        except ValueError:
            filename_date = None

    found = _labelled_date(blocks)
    if found:
        doc_date, label, source = found[0], found[1], "body"
        if filename_date and filename_date != doc_date:
            notes["filename_date_mismatch"] = filename_date.isoformat()
    elif filename_date:
        doc_date, label, source = filename_date, None, "filename"
    else:
        doc_date, label, source = None, None, None

    version = supersedes = None
    for block in blocks[:HEADER_SCAN_BLOCKS]:
        line = block.text.lstrip("- ").strip()
        if version is None and (m := _VERSION.match(line)):
            version = m[1]
        if supersedes is None and (m := _SUPERSEDES.match(line)):
            supersedes = m[1]

    return DocumentMetadata(
        title=title,
        family_key=family_key_for(title),
        document_date=doc_date,
        date_label=label,
        date_source=source,
        version_label=version,
        supersedes=supersedes,
        notes=notes,
    )
