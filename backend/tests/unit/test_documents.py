"""Text extraction, metadata (title/date/version/family) and chunking.

Uses the real sample documents *and* synthetic ones built here, so the logic is shown to work on
files it has never seen (different fonts, styles, labels and layouts).
"""

import io
from datetime import date

import docx
import pymupdf
import pytest

from app.services.documents.chunker import HEADER_SECTION, build_chunks
from app.services.documents.extractors import extract, extract_docx, extract_pdf, extract_txt
from app.services.documents.metadata import extract_metadata, family_key_for, parse_date
from app.services.documents.types import Block, ExtractedDocument

# ------------------------------------------------------------------ sample bundle


EXPECTED = {
    # filename: (title, date, label, version, supersedes, family, section that must exist)
    "VoltKart_Return_Policy_2024-04-01.pdf": (
        "VoltKart Return & Refund Policy",
        date(2024, 4, 1),
        "Document Date",
        "1.0",
        None,
        "voltkart return refund policy",
        "4. Damaged on Delivery",
    ),
    "VoltKart_Return_Policy_2025-01-15.docx": (
        "VoltKart Return & Refund Policy",
        date(2025, 1, 15),
        "Document Date",
        "2.0",
        "1.0",
        "voltkart return refund policy",
        "5. Non-Returnable Items",
    ),
    "VoltKart_Return_Policy_2025-09-01.txt": (
        "VOLTKART RETURN & REFUND POLICY",
        date(2025, 9, 1),
        "Document Date",
        "3.0",
        "2.0",
        "voltkart return refund policy",
        "1. Return Window",
    ),
    "JD_ML_Engineer_2025-03-10.docx": (
        "Job Description: Machine Learning Engineer",
        date(2025, 3, 10),
        "Document Date",
        None,
        None,
        "job description machine learning engineer",
        "Key Details",
    ),
    "JD_ML_Engineer_2025-10-20.pdf": (
        "Job Description: Machine Learning Engineer",
        date(2025, 10, 20),
        "Document Date",
        None,
        None,
        "job description machine learning engineer",
        "Key Details",
    ),
    "VoltKart_Warranty_Terms_2024-07-01.txt": (
        "VOLTCARE EXTENDED WARRANTY TERMS",
        date(2024, 7, 1),
        "Effective Date",
        "2024.1",
        None,
        "voltcare extended warranty terms",
        "Claims",
    ),
    "VoltKart_Warranty_Terms_2026-02-01.docx": (
        "VoltCare Extended Warranty Terms",
        date(2026, 2, 1),
        "Effective Date",
        "2026.1",
        "2024.1",
        "voltcare extended warranty terms",
        "Price",
    ),
    "VoltKart_Store_Operations_Notice_2025-11-05.pdf": (
        "Store Operations Notice: Winter 2025",
        date(2025, 11, 5),
        "Document Date",
        None,
        None,
        "store operations notice winter",
        "Store-Specific Changes",
    ),
}


@pytest.mark.parametrize("filename", sorted(EXPECTED))
def test_sample_document_metadata(sample_bundle, filename):
    title, d, label, version, supersedes, family, section = EXPECTED[filename]
    path = sample_bundle / "documents" / filename
    extracted = extract(path.suffix[1:], path.read_bytes())
    meta = extract_metadata(extracted, filename)
    assert (meta.title, meta.document_date, meta.date_label, meta.date_source) == (title, d, label, "body")
    assert (meta.version_label, meta.supersedes, meta.family_key) == (version, supersedes, family)
    assert meta.notes == {}  # body date agrees with the filename date
    assert section in [b.text for b in extracted.blocks if b.kind == "heading"]


def test_sample_pdf_chunks_cite_page_and_section(sample_bundle):
    path = sample_bundle / "documents" / "VoltKart_Return_Policy_2024-04-01.pdf"
    chunks = build_chunks(extract_pdf(path.read_bytes()).blocks)
    by_section = {c.section: c for c in chunks}
    assert chunks[0].section == HEADER_SECTION and "Document Date: 1 April 2024" in chunks[0].text
    damaged = by_section["4. Damaged on Delivery"]
    assert damaged.page == 1 and "48 hours" in damaged.text
    assert "earphones" in by_section["6. Non-Returnable Items"].text
    # Each section is its own chunk: the 48-hour rule is not mixed into the refund section.
    assert "48 hours" not in by_section["5. Refund Timeline"].text


# ------------------------------------------------------------------ dates and families


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2025-09-01", date(2025, 9, 1)),
        ("1 April 2024", date(2024, 4, 1)),
        ("20th October 2025", date(2025, 10, 20)),
        ("April 1, 2024", date(2024, 4, 1)),
        ("Sept 5 2025", date(2025, 9, 5)),
        ("01/04/2024", None),  # ambiguous day/month: not guessed
        ("31 February 2025", None),
        ("no date here", None),
    ],
)
def test_parse_date(text, expected):
    assert parse_date(text) == expected


def test_family_key_ignores_case_dates_versions_and_revision_words():
    keys = {
        family_key_for("VoltKart Return & Refund Policy"),
        family_key_for("VOLTKART RETURN & REFUND POLICY"),
        family_key_for("VoltKart Return and Refund Policy (Revised) v2.1"),
        family_key_for("VoltKart Return & Refund Policy - 15 January 2025"),
    }
    assert keys == {"voltkart return refund policy"}
    assert family_key_for("Job Description: Machine Learning Engineer") != family_key_for(
        "Job Description: Data Analyst"
    )


def _doc(*lines: tuple[str, str]) -> ExtractedDocument:
    return ExtractedDocument(blocks=[Block(text, kind) for kind, text in lines])  # type: ignore[arg-type]


def test_date_falls_back_to_filename_and_flags_mismatch():
    no_body_date = _doc(("title", "Leave Policy"), ("paragraph", "Employees get 20 days."))
    meta = extract_metadata(no_body_date, "Leave_Policy_2023-02-01.txt")
    assert (meta.document_date, meta.date_source, meta.date_label) == (date(2023, 2, 1), "filename", None)

    disagree = _doc(("title", "Leave Policy"), ("paragraph", "Effective Date: 5 March 2023"))
    meta = extract_metadata(disagree, "Leave_Policy_2023-02-01.txt")
    assert meta.document_date == date(2023, 3, 5)  # the body wins
    assert meta.notes == {"filename_date_mismatch": "2023-02-01"}


def test_other_dates_are_not_mistaken_for_the_document_date():
    doc = _doc(
        ("title", "Job Description: Analyst"),
        ("list_item", "- Application deadline: 15 December 2025"),
        ("paragraph", "Issued by: HR"),
    )
    meta = extract_metadata(doc, "jd.txt")
    assert meta.document_date is None and meta.date_source is None


# ------------------------------------------------------------------ unseen formats


def _pdf(pages: list[list[tuple[str, float, str]]]) -> bytes:
    """Build a PDF: each page is a list of (text, fontsize, fontname)."""
    pdf = pymupdf.open()
    for lines in pages:
        page = pdf.new_page()
        y = 72
        for text, size, font in lines:
            page.insert_text((72, y), text, fontsize=size, fontname=font)
            y += size * 2
    data = pdf.tobytes()
    pdf.close()
    return data


def test_pdf_with_other_fonts_multiple_pages_and_page_numbers():
    data = _pdf(
        [
            [
                ("Travel Expense Guidelines", 22, "tibo"),
                ("Effective Date: 2026-01-01", 11, "tiro"),
                ("Meals", 15, "tibo"),
                ("Meals are reimbursed up to INR 1,500 per day.", 11, "tiro"),
                ("1", 9, "tiro"),
            ],
            [
                ("Hotels", 15, "tibo"),
                ("Hotels are capped at INR 6,000 per night.", 11, "tiro"),
                ("2", 9, "tiro"),
            ],
        ]
    )
    extracted = extract_pdf(data)
    meta = extract_metadata(extracted, "travel.pdf")
    assert meta.title == "Travel Expense Guidelines"
    assert meta.document_date == date(2026, 1, 1) and meta.date_label == "Effective Date"
    assert [b.text for b in extracted.blocks if b.kind == "heading"] == ["Meals", "Hotels"]
    assert all(b.text not in {"1", "2"} for b in extracted.blocks)  # page numbers dropped
    chunks = {c.section: c for c in build_chunks(extracted.blocks)}
    assert chunks["Meals"].page == 1 and chunks["Hotels"].page == 2


def test_section_spanning_two_pages_is_split_per_page():
    data = _pdf(
        [
            [("Policy", 20, "hebo"), ("Rules", 14, "hebo"), ("Rule one applies.", 10, "helv")],
            [("Rule two applies.", 10, "helv")],
        ]
    )
    chunks = [c for c in build_chunks(extract_pdf(data).blocks) if c.section == "Rules"]
    assert [(c.page, c.text.splitlines()[-1]) for c in chunks] == [
        (1, "Rule one applies."),
        (2, "Rule two applies."),
    ]
    assert all(c.text.startswith("Rules\n") for c in chunks)  # heading repeated for context


def test_docx_with_bold_headings_lists_and_tables():
    d = docx.Document()
    d.add_paragraph("Holiday Calendar 2026", style="Title")
    d.add_paragraph("Document Date: 3 January 2026")
    p = d.add_paragraph()
    p.add_run("Public Holidays").bold = True  # no Heading style, just bold
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Holiday", "Date"
    table.cell(1, 0).text, table.cell(1, 1).text = "Republic Day", "26 January"
    d.add_paragraph("Offices close at 1 pm.", style="List Bullet")
    buf = io.BytesIO()
    d.save(buf)

    extracted = extract_docx(buf.getvalue())
    kinds = [(b.kind, b.text) for b in extracted.blocks]
    assert kinds == [
        ("title", "Holiday Calendar 2026"),
        ("paragraph", "Document Date: 3 January 2026"),
        ("heading", "Public Holidays"),
        ("table", "Holiday | Date\nRepublic Day | 26 January"),
        ("list_item", "- Offices close at 1 pm."),
    ]
    meta = extract_metadata(extracted, "holidays.docx")
    assert meta.family_key == "holiday calendar"


def test_txt_without_underlines():
    text = (
        b"Remote Work Policy\n"
        b"Document Date: 2 May 2025\n\n"
        b"1. Eligibility\n"
        b"All permanent staff may work remotely\n"
        b"up to two days a week.\n\n"
        b"2. Equipment\n"
        b"- Laptop provided\n"
        b"- Monitor on request\n"
    )
    extracted = extract_txt(text)
    assert extracted.blocks[0].kind == "title"
    assert [b.text for b in extracted.blocks if b.kind == "heading"] == ["1. Eligibility", "2. Equipment"]
    chunks = {c.section: c for c in build_chunks(extracted.blocks)}
    assert "up to two days a week" in chunks["1. Eligibility"].text  # wrapped lines joined
    assert chunks["2. Equipment"].text == "2. Equipment\n- Laptop provided\n- Monitor on request"


def test_long_section_is_split_with_heading_repeated():
    blocks = [Block("Terms", "heading")] + [Block(f"Clause {i}. " + "x" * 300, "paragraph") for i in range(6)]
    chunks = build_chunks(blocks, max_chars=800)
    assert len(chunks) > 1
    assert all(len(c.text) <= 800 and c.text.startswith("Terms\n") for c in chunks)
    joined = "".join(c.text for c in chunks)
    assert all(f"Clause {i}." in joined for i in range(6))  # nothing lost
