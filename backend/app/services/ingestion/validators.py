"""Upload validation: extension allow-list, size limit, and a content check per type.

The content check stops mislabelled or corrupt files early (e.g. an .exe renamed to .pdf, or a
binary file named .csv) with a clear message, instead of failing deep inside a parser.
"""

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import PurePath

from app.core.errors import FileTooLargeError, UnsupportedFileError

TEXT_ENCODINGS = ("utf-8-sig", "cp1252")


@dataclass(frozen=True)
class ValidatedUpload:
    filename: str  # sanitized display name
    kind: str  # csv | pdf | docx | txt
    extension: str  # ".csv"


def sanitize_filename(raw: str | None) -> str:
    """Keep only the base name, drop control characters, cap length."""
    name = PurePath((raw or "").replace("\\", "/")).name
    name = "".join(ch for ch in unicodedata.normalize("NFC", name) if unicodedata.category(ch)[0] != "C")
    name = re.sub(r"\s+", " ", name).strip()
    if len(name) > 255:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: 250 - len(ext)] + dot + ext) if dot else name[:255]
    return name


def decode_text(data: bytes) -> str:
    """Decode a text upload (UTF-8 with optional BOM, else Windows-1252)."""
    for enc in TEXT_ENCODINGS:
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise UnsupportedFileError("The file is not readable text (unsupported encoding).")


def _looks_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


def validate_upload(
    raw_filename: str | None, data: bytes, *, allowed: list[str], max_bytes: int
) -> ValidatedUpload:
    filename = sanitize_filename(raw_filename)
    if not filename:
        raise UnsupportedFileError("The file has no name.")
    extension = PurePath(filename).suffix.lower()
    allowed_norm = [e.lower() if e.startswith(".") else f".{e.lower()}" for e in allowed]
    if extension not in allowed_norm:
        raise UnsupportedFileError(
            f"'{filename}' is not a supported file type. Allowed: {', '.join(allowed_norm)}.",
            details={"filename": filename, "extension": extension},
        )
    if len(data) == 0:
        raise UnsupportedFileError(f"'{filename}' is empty.", details={"filename": filename})
    if len(data) > max_bytes:
        raise FileTooLargeError(
            f"'{filename}' is {len(data) / 1_048_576:.1f} MB; the limit is {max_bytes / 1_048_576:.0f} MB.",
            details={"filename": filename, "size_bytes": len(data), "max_bytes": max_bytes},
        )

    kind = extension.lstrip(".")
    if kind == "pdf" and not data.lstrip()[:5] == b"%PDF-":
        raise UnsupportedFileError(f"'{filename}' is not a valid PDF.", details={"filename": filename})
    if kind == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                if "word/document.xml" not in zf.namelist():
                    raise UnsupportedFileError(f"'{filename}' is not a valid Word (.docx) document.")
        except zipfile.BadZipFile as exc:
            raise UnsupportedFileError(
                f"'{filename}' is not a valid Word (.docx) document.", details={"filename": filename}
            ) from exc
    if kind in ("csv", "txt", "md"):
        if _looks_binary(data):
            raise UnsupportedFileError(f"'{filename}' looks like a binary file, not text.")
        decode_text(data)
    return ValidatedUpload(filename=filename, kind=kind, extension=extension)
