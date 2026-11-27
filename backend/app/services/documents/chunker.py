"""Section-aware chunking.

One chunk per section (heading + its body), so a chunk is a self-contained, citable unit such as
"4. Damaged on Delivery". Rules:
- The material before the first heading (title, date, version) becomes a "Document header" chunk,
  so dates/versions are citable too.
- A chunk never spans two PDF pages, so every page citation is exact.
- Oversized sections are split at block (then sentence) boundaries; each piece repeats the heading.
"""

import re

from app.services.documents.types import Block, ChunkDraft

HEADER_SECTION = "Document header"
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _split_long(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    pieces, current = [], ""
    for sentence in _SENTENCE_END.split(text):
        while len(sentence) > max_chars:  # a single huge "sentence": hard wrap
            if current:
                pieces.append(current)
                current = ""
            pieces.append(sentence[:max_chars])
            sentence = sentence[max_chars:]
        if current and len(current) + 1 + len(sentence) > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def build_chunks(blocks: list[Block], max_chars: int = 1200) -> list[ChunkDraft]:
    # Character offsets refer to the document text formed by joining block texts with "\n".
    offsets, pos = [], 0
    for b in blocks:
        offsets.append(pos)
        pos += len(b.text) + 1

    chunks: list[ChunkDraft] = []
    section = HEADER_SECTION
    heading_text: str | None = None
    buf: list[tuple[Block, int]] = []  # body blocks with their offsets

    def emit() -> None:
        if not buf:
            return
        page = buf[0][0].page
        prefix = f"{heading_text}\n" if heading_text else ""
        body_parts: list[str] = []
        start = buf[0][1]
        end = buf[-1][1] + len(buf[-1][0].text)

        def push(parts: list[str], s: int, e: int) -> None:
            chunks.append(ChunkDraft(prefix + "\n".join(parts), section, page, s, e))

        size = len(prefix)
        piece_start = start
        for block, off in buf:
            for part in _split_long(block.text, max(200, max_chars - len(prefix))):
                if body_parts and size + len(part) + 1 > max_chars:
                    push(body_parts, piece_start, off)
                    body_parts, size, piece_start = [], len(prefix), off
                body_parts.append(part)
                size += len(part) + 1
        if body_parts:
            push(body_parts, piece_start, end)
        buf.clear()

    for block, off in zip(blocks, offsets, strict=True):
        if block.kind == "heading":
            emit()
            section, heading_text = block.text, block.text
            # Keep the heading's own offset as the chunk start if the section has a body.
            continue
        if buf and block.page != buf[0][0].page:
            emit()  # never let a chunk cross a page boundary
        buf.append((block, off))
    emit()

    # A heading with no body (e.g. last line of a page) would otherwise be lost; it carries no facts.
    return chunks
