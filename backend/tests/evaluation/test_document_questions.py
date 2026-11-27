"""Assignment document questions (Q6-Q12) through the REAL embedding model and LLM.

Run with:  RUN_LLM_TESTS=1 pytest tests/evaluation -v
Expected answers: docs/DATA_FINDINGS.md section 4B. Checks both the stated facts and that the
citations point at the right file / version / section.
"""

import re

import pytest

pytestmark = [pytest.mark.db, pytest.mark.llm, pytest.mark.evaluation]


@pytest.fixture(scope="module")
def ask(test_database_url, tmp_path_factory, sample_bundle):
    import os

    from app.core import config
    from app.db.session import _session_factory
    from app.services.ingestion.pipeline import IngestionService
    from app.services.rag.answerer import DocumentAnswerer
    from app.services.storage.local import get_storage
    from tests.conftest import reset_app_data

    os.environ["STORAGE_LOCAL_DIR"] = str(tmp_path_factory.mktemp("storage"))
    config.get_settings.cache_clear()
    session = _session_factory()()
    service = IngestionService(session, get_storage(), config.get_settings())
    for path in sorted((sample_bundle / "documents").iterdir()):
        assert service.ingest(path.name, path.read_bytes()).file.status == "ready"
    answerer = DocumentAnswerer(session)
    yield answerer.answer
    session.close()
    reset_app_data()
    os.environ.pop("STORAGE_LOCAL_DIR", None)
    config.get_settings.cache_clear()


def _cites(ans, filename, section=None):
    return any(c.filename == filename and (section is None or c.section == section) for c in ans.citations)


def _text(ans) -> str:
    text = re.sub(r"\[E\d+\]", "", ans.answer).replace("‑", "-")
    return re.sub(r"[   ]", " ", text).lower()  # models sometimes emit non-breaking spaces


def test_q6_gold_return_window(ask):
    a = ask("What is the return window for Gold members?")
    assert a.status == "found" and "30 days" in _text(a)
    assert _cites(a, "VoltKart_Return_Policy_2025-09-01.txt", "1. Return Window")


def test_q7_refund_business_days(ask):
    a = ask("How many business days does a refund take?")
    assert a.status == "found" and "5 business days" in _text(a)
    assert _cites(a, "VoltKart_Return_Policy_2025-09-01.txt", "3. Refund Timeline")


def test_q8_damaged_on_delivery_only_in_older_version(ask):
    a = ask("How soon must a customer report a product damaged on delivery?")
    text = _text(a)
    assert a.status == "found" and "48 hours" in text
    assert _cites(a, "VoltKart_Return_Policy_2024-04-01.pdf", "4. Damaged on Delivery")
    page = next(c.page for c in a.citations if c.section == "4. Damaged on Delivery")
    assert page == 1
    assert "2024" in text  # says which (older) version the fact comes from


def test_q9_opened_earbuds(ask):
    a = ask("Are opened earbuds returnable?")
    text = _text(a)
    assert a.status == "found" and re.search(r"\bnot\b|\bno\b", text)
    assert _cites(a, "VoltKart_Return_Policy_2025-01-15.docx", "5. Non-Returnable Items")
    assert "2025-01-15" in text or "january 2025" in text


def test_q10_ml_engineer_location_mode_salary(ask):
    a = ask("What is the location, work mode and salary range for the Machine Learning Engineer role?")
    text = _text(a)
    assert a.status == "found"
    assert "hyderabad" in text and "hybrid" in text and "16" in text and "24" in text
    assert _cites(a, "JD_ML_Engineer_2025-10-20.pdf", "Key Details")


def test_q11_reports_to_only_in_older_jd(ask):
    a = ask("Who does the Machine Learning Engineer report to?")
    text = _text(a)
    assert a.status == "found" and "ananya rao" in text
    assert _cites(a, "JD_ML_Engineer_2025-03-10.docx", "Key Details")
    assert "2025-03-10" in text or "march 2025" in text


def test_q12_voltcare_cost_and_claim_limit(ask):
    a = ask("How much does VoltCare cost, and is there a limit on the number of claims?")
    text = _text(a)
    assert a.status == "found" and "10" in text and "18" in text
    assert _cites(a, "VoltKart_Warranty_Terms_2026-02-01.docx", "Price")
    # The claim limit exists only in the 2024 terms and must be attributed to them.
    assert re.search(r"\b(2|two)\b[^.]*claims?|claims?[^.]*\b(2|two)\b", text)
    assert _cites(a, "VoltKart_Warranty_Terms_2024-07-01.txt", "Claims") and "2024" in text


def test_question_not_covered_by_documents(ask):
    a = ask("What is VoltKart's parental leave policy?")
    assert a.status == "not_found" and a.citations == []
