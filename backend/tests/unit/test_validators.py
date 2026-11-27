"""Upload validation: type allow-list, size, and content checks."""

import io
import zipfile

import pytest

from app.core.errors import FileTooLargeError, UnsupportedFileError
from app.services.ingestion.validators import decode_text, sanitize_filename, validate_upload

ALLOWED = [".csv", ".pdf", ".docx", ".txt"]


def _validate(name: str, data: bytes, max_bytes: int = 1000):
    return validate_upload(name, data, allowed=ALLOWED, max_bytes=max_bytes)


def _docx_bytes(with_document: bool = True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml" if with_document else "other.xml", "<x/>")
    return buf.getvalue()


@pytest.mark.parametrize(
    ("name", "data", "kind"),
    [
        ("orders.csv", b"a,b\n1,2\n", "csv"),
        ("Policy.PDF", b"%PDF-1.7 ...", "pdf"),
        ("notes.txt", b"hello", "txt"),
        ("jd.docx", _docx_bytes(), "docx"),
    ],
)
def test_accepts_supported_files(name, data, kind):
    assert _validate(name, data).kind == kind


@pytest.mark.parametrize("name", ["malware.exe", "sheet.xlsx", "noextension", "archive.zip"])
def test_rejects_unsupported_extensions(name):
    with pytest.raises(UnsupportedFileError):
        _validate(name, b"data")


def test_rejects_empty_and_oversized():
    with pytest.raises(UnsupportedFileError, match="empty"):
        _validate("a.csv", b"")
    with pytest.raises(FileTooLargeError):
        _validate("a.csv", b"x" * 1001, max_bytes=1000)


def test_content_must_match_extension():
    with pytest.raises(UnsupportedFileError, match="not a valid PDF"):
        _validate("fake.pdf", b"MZ\x90\x00 this is an exe")
    with pytest.raises(UnsupportedFileError, match="not a valid Word"):
        _validate("fake.docx", b"plain text")
    with pytest.raises(UnsupportedFileError, match="not a valid Word"):
        _validate("fake.docx", _docx_bytes(with_document=False))
    with pytest.raises(UnsupportedFileError, match="binary"):
        _validate("data.csv", b"a,b\n\x00\x01\x02")


def test_filename_is_sanitized():
    assert sanitize_filename("../../etc/passwd.csv") == "passwd.csv"
    assert sanitize_filename("C:\\Users\\me\\orders.csv") == "orders.csv"
    assert sanitize_filename("bad\x00name\n.txt") == "badname.txt"
    long = "a" * 300 + ".csv"
    assert len(sanitize_filename(long)) <= 255 and sanitize_filename(long).endswith(".csv")


def test_decode_text_handles_bom_and_windows_1252():
    assert decode_text("\ufeffcol\n".encode()) == "col\n"
    assert decode_text("caf\u00e9 \u20b9".encode()) == "caf\u00e9 \u20b9"
    assert decode_text("caf\u00e9".encode("cp1252")) == "caf\u00e9"
