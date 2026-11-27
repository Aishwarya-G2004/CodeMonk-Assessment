"""PDF / DOCX / TXT -> ordered Blocks (title, headings, paragraphs, list items, tables).

Heading detection is relative, not hard-coded: in PDFs a heading is text noticeably larger (or
bold and short) compared with the document's own body font size; in DOCX it comes from paragraph
styles (with a bold-short-paragraph fallback); in TXT from underlines, numbering or capitals.
"""

import io
import re
from collections import Counter

import docx
import pymupdf
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.errors import UnsupportedFileError
from app.services.documents.types import Block, ExtractedDocument
from app.services.ingestion.validators import decode_text

_BULLET = re.compile(r"^\s*(?:[-•–*●▪]|\(?[a-z0-9]{1,2}[.)])\s+", re.IGNORECASE)
_PAGE_NUMBER = re.compile(r"^\s*(?:page\s*)?\d+\s*(?:(?:of|/)\s*\d+)?\s*$", re.IGNORECASE)
_NUMBERED_HEADING = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+\S.{0,90}$")
_MAX_HEADING_CHARS = 120
# "Document Date: 1 April 2024", "Version: 1.0", "Owner: Customer Experience Team"
_KEY_VALUE = re.compile(r"^[A-Z][A-Za-z0-9 /&()'.-]{0,40}:\s+\S")


def _clean(text: str) -> str:
    text = text.replace(" ", " ").replace("­", "")
    return re.sub(r"[ \t]+", " ", text).strip()


def _normalize_bullet(text: str) -> str:
    m = re.match(r"^\s*[-•–*●▪]\s+", text)
    return f"- {text[m.end() :]}" if m else text


# ---------------------------------------------------------------- PDF
def extract_pdf(data: bytes) -> ExtractedDocument:
    try:
        pdf = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # pymupdf raises several types for corrupt input
        raise UnsupportedFileError(f"Could not open PDF: {exc}") from exc
    if pdf.needs_pass:
        raise UnsupportedFileError("The PDF is password-protected.")

    raw: list[tuple[int, str, float, bool, int]] = []  # (page, text, size, bold, line_count)
    size_chars: Counter[float] = Counter()
    for page_index, page in enumerate(pdf, start=1):
        for block in page.get_text("dict", sort=True)["blocks"]:
            if block.get("type") != 0:
                continue  # images
            styled: list[tuple[str, float, bool]] = []  # one entry per line: (text, size, bold)
            for line in block["lines"]:
                spans = [s for s in line["spans"] if s["text"].strip()]
                if not spans:
                    continue
                for s in spans:
                    size_chars[round(s["size"], 1)] += len(s["text"])
                styled.append(
                    (
                        "".join(s["text"] for s in spans),
                        max(round(s["size"], 1) for s in spans),
                        all(bool(s["flags"] & 16) or "bold" in s["font"].lower() for s in spans),
                    )
                )
            # A PDF "block" can mix a heading with body lines; split wherever the line style changes.
            groups: list[list[tuple[str, float, bool]]] = []
            for item in styled:
                if groups and groups[-1][-1][1:] == item[1:]:
                    groups[-1].append(item)
                else:
                    groups.append([item])
            for group in groups:
                lines = [_clean(t) for t, _, _ in group]
                size, bold = group[0][1], group[0][2]
                if len(lines) > 1 and all(_KEY_VALUE.match(ln) for ln in lines):
                    # A metadata header: keep each "Label: value" line separate.
                    raw.extend((page_index, ln, size, bold, 1) for ln in lines)
                    continue
                text = _clean(" ".join(lines))
                if text and not _PAGE_NUMBER.match(text):
                    raw.append((page_index, text, size, bold, len(lines)))
    page_count = pdf.page_count
    embedded_title = (pdf.metadata or {}).get("title") or None
    pdf.close()

    if not raw:
        raise UnsupportedFileError("The PDF has no extractable text (it may be a scanned image).")

    body_size = size_chars.most_common(1)[0][0]
    max_size = max(r[2] for r in raw)
    heading_sizes = sorted({r[2] for r in raw if r[2] >= body_size * 1.15}, reverse=True)

    blocks: list[Block] = []
    title_done = False
    for page_index, text, size, bold, n_lines in raw:
        is_heading = size >= body_size * 1.15 or (bold and n_lines == 1 and len(text) <= _MAX_HEADING_CHARS)
        if is_heading and not title_done and page_index == 1 and size == max_size and size > body_size:
            blocks.append(Block(text, "title", page_index))
            title_done = True
        elif is_heading and len(text) <= _MAX_HEADING_CHARS:
            level = heading_sizes.index(size) + 1 if size in heading_sizes else len(heading_sizes) + 1
            if title_done and heading_sizes and size == heading_sizes[0]:
                level = 1
            blocks.append(Block(text, "heading", page_index, level=max(1, level - (1 if title_done else 0))))
        elif _BULLET.match(text):
            blocks.append(Block(_normalize_bullet(text), "list_item", page_index))
        else:
            blocks.append(Block(text, "paragraph", page_index))
    return ExtractedDocument(blocks=blocks, page_count=page_count, embedded_title=embedded_title)


# ---------------------------------------------------------------- DOCX
def _iter_docx_body(document: DocxDocument):
    """Paragraphs and tables in document order (python-docx lists them separately)."""
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, document)
        elif child.tag == qn("w:tbl"):
            yield Table(child, document)


def _docx_paragraph_block(p: Paragraph) -> Block | None:
    text = _clean(p.text)
    if not text:
        return None
    style = (p.style.name if p.style is not None else "") or ""
    low = style.lower()
    if low == "title":
        return Block(text, "title")
    m = re.match(r"heading\s*(\d+)", low)
    if m:
        return Block(text, "heading", level=int(m.group(1)))
    has_numbering = p._p.pPr is not None and p._p.pPr.numPr is not None
    if "list" in low or has_numbering:
        return Block(f"- {text}" if not _BULLET.match(text) else _normalize_bullet(text), "list_item")
    runs = [r for r in p.runs if r.text.strip()]
    if runs and all(r.bold for r in runs) and len(text) <= _MAX_HEADING_CHARS and not text.endswith("."):
        return Block(text, "heading", level=2)
    return Block(_normalize_bullet(text), "list_item" if _BULLET.match(text) else "paragraph")


def extract_docx(data: bytes) -> ExtractedDocument:
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise UnsupportedFileError(f"Could not open Word document: {exc}") from exc

    blocks: list[Block] = []
    for item in _iter_docx_body(document):
        if isinstance(item, Paragraph):
            block = _docx_paragraph_block(item)
            if block:
                blocks.append(block)
        else:
            rows = []
            for row in item.rows:
                cells = [_clean(c.text) for c in row.cells]
                # Merged cells repeat their text; collapse consecutive duplicates.
                deduped = [c for i, c in enumerate(cells) if i == 0 or c != cells[i - 1]]
                if any(deduped):
                    rows.append(" | ".join(deduped))
            if rows:
                blocks.append(Block("\n".join(rows), "table"))
    if not blocks:
        raise UnsupportedFileError("The Word document has no text.")
    core_title = document.core_properties.title or None
    return ExtractedDocument(blocks=blocks, page_count=None, embedded_title=core_title)


# ---------------------------------------------------------------- TXT
def _is_underline(line: str, char: str) -> bool:
    s = line.strip()
    return len(s) >= 3 and set(s) == {char}


def extract_txt(data: bytes) -> ExtractedDocument:
    lines = decode_text(data).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[Block] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            blocks.append(Block(_clean(" ".join(paragraph)), "paragraph"))
            paragraph.clear()

    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        stripped = _clean(line)
        if not stripped:
            flush()
        elif _is_underline(nxt, "=") and len(stripped) <= _MAX_HEADING_CHARS:
            flush()
            kind = "title" if not any(b.kind == "title" for b in blocks) else "heading"
            blocks.append(Block(stripped, kind, level=1))
            i += 1  # skip the underline
        elif _is_underline(nxt, "-") and len(stripped) <= _MAX_HEADING_CHARS:
            flush()
            blocks.append(Block(stripped, "heading", level=1))
            i += 1
        elif _is_underline(line, "=") or _is_underline(line, "-"):
            flush()  # stray rule line
        elif _KEY_VALUE.match(stripped) and len(stripped) <= _MAX_HEADING_CHARS * 2:
            flush()
            blocks.append(Block(stripped, "paragraph"))
        elif _BULLET.match(stripped) and not _NUMBERED_HEADING.match(stripped) or stripped.startswith("- "):
            flush()
            blocks.append(Block(_normalize_bullet(stripped), "list_item"))
        elif (
            len(stripped) <= 80
            and not stripped.endswith((".", ":", ","))
            and (
                stripped.isupper() and any(c.isalpha() for c in stripped) or _NUMBERED_HEADING.match(stripped)
            )
            and not paragraph
        ):
            flush()
            kind = "title" if not blocks and stripped.isupper() else "heading"
            blocks.append(Block(stripped, kind, level=1))
        else:
            paragraph.append(stripped)
        i += 1
    flush()
    if not blocks:
        raise UnsupportedFileError("The text file is empty.")
    if (
        not any(b.kind == "title" for b in blocks)
        and blocks[0].kind in ("paragraph", "heading")
        and len(blocks[0].text) <= _MAX_HEADING_CHARS
    ):
        blocks[0].kind = "title"  # first short line of a plain text file is its title
    return ExtractedDocument(blocks=blocks, page_count=None, embedded_title=None)


# ---------------------------------------------------------------- Markdown
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_MD_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _md_inline(text: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", text)  # code spans
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)  # bold
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # links -> text
    return _clean(text)


def extract_markdown(data: bytes) -> ExtractedDocument:
    lines = decode_text(data).replace("\r\n", "\n").split("\n")
    blocks: list[Block] = []
    paragraph: list[str] = []
    table: list[str] = []

    def flush() -> None:
        if paragraph:
            blocks.append(Block(_md_inline(" ".join(paragraph)), "paragraph"))
            paragraph.clear()
        if table:
            blocks.append(Block("\n".join(table), "table"))
            table.clear()

    in_code = False
    for raw in lines:
        line = raw.rstrip()
        if line.strip().startswith("```"):
            flush()
            in_code = not in_code
            continue
        if in_code:
            paragraph.append(line.strip())
            continue
        if line.strip().startswith("|"):
            if paragraph:
                flush()
            if not _MD_TABLE_RULE.match(line):
                cells = [_md_inline(c) for c in line.strip().strip("|").split("|")]
                table.append(" | ".join(cells))
            continue
        if table:
            flush()
        if not line.strip():
            flush()
        elif m := _MD_HEADING.match(line):
            flush()
            level = len(m.group(1))
            kind = "title" if level == 1 and not any(b.kind == "title" for b in blocks) else "heading"
            blocks.append(Block(_md_inline(m.group(2)), kind, level=max(1, level - 1)))
        elif _BULLET.match(line):
            flush()
            blocks.append(Block(_normalize_bullet(_md_inline(line)), "list_item"))
        else:
            paragraph.append(line.strip())
    flush()
    if not blocks:
        raise UnsupportedFileError("The Markdown file is empty.")
    return ExtractedDocument(blocks=blocks, page_count=None, embedded_title=None)


def extract(kind: str, data: bytes) -> ExtractedDocument:
    match kind:
        case "pdf":
            return extract_pdf(data)
        case "docx":
            return extract_docx(data)
        case "txt":
            return extract_txt(data)
        case "md":
            return extract_markdown(data)
    raise UnsupportedFileError(f"No text extractor for '{kind}' files.")
