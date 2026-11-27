"""Retrieval + version resolution on the sample documents with the REAL embedding model.

No LLM involved: this checks that the evidence handed to the model contains the passage that
answers each assignment question, from the right version, correctly labelled.
"""

import pytest

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def answerer(test_database_url, tmp_path_factory, sample_bundle):
    import os

    from app.core import config
    from app.db.session import _session_factory
    from app.services.ingestion.pipeline import IngestionService
    from app.services.rag.answerer import DocumentAnswerer
    from app.services.storage.local import get_storage
    from tests.conftest import reset_app_data
    from tests.fakes import ScriptedLLM

    os.environ["STORAGE_LOCAL_DIR"] = str(tmp_path_factory.mktemp("storage"))
    config.get_settings.cache_clear()
    session = _session_factory()()
    service = IngestionService(session, get_storage(), config.get_settings())  # real embedder
    for path in sorted((sample_bundle / "documents").iterdir()):
        assert service.ingest(path.name, path.read_bytes()).file.status == "ready"
    yield DocumentAnswerer(session, llm=ScriptedLLM())
    session.close()
    reset_app_data()
    os.environ.pop("STORAGE_LOCAL_DIR", None)
    config.get_settings.cache_clear()


def _find(evidence, filename, section):
    return [i for i in evidence.items if i.version.filename == filename and i.chunk.section == section]


@pytest.mark.parametrize(
    ("question", "filename", "section", "status"),
    [
        (
            "What is the return window for Gold members?",
            "VoltKart_Return_Policy_2025-09-01.txt",
            "1. Return Window",
            "latest",
        ),
        (
            "How many business days does a refund take?",
            "VoltKart_Return_Policy_2025-09-01.txt",
            "3. Refund Timeline",
            "latest",
        ),
        (
            "How soon must a customer report a product damaged on delivery?",
            "VoltKart_Return_Policy_2024-04-01.pdf",
            "4. Damaged on Delivery",
            "superseded",
        ),
        (
            "Are opened earbuds returnable?",
            "VoltKart_Return_Policy_2025-01-15.docx",
            "5. Non-Returnable Items",
            "superseded",
        ),
        (
            "What is the location, work mode and salary range for the Machine Learning Engineer role?",
            "JD_ML_Engineer_2025-10-20.pdf",
            "Key Details",
            "latest",
        ),
        (
            "Who does the Machine Learning Engineer report to?",
            "JD_ML_Engineer_2025-03-10.docx",
            "Key Details",
            "superseded",
        ),
        (
            "How much does VoltCare cost, and is there a limit on the number of claims?",
            "VoltKart_Warranty_Terms_2026-02-01.docx",
            "Price",
            "latest",
        ),
        (
            "How much does VoltCare cost, and is there a limit on the number of claims?",
            "VoltKart_Warranty_Terms_2024-07-01.txt",
            "Claims",
            "superseded",
        ),
    ],
)
def test_answering_passage_is_in_the_evidence(answerer, question, filename, section, status):
    evidence = answerer.gather_evidence(question)
    hits = _find(evidence, filename, section)
    got = [(i.version.filename, i.chunk.section) for i in evidence.items]
    assert hits, f"{filename} / {section} missing; got {got}"
    assert hits[0].version.status == status
    # The family's other versions are present too (so the model can compare / notice omissions).
    family = next(f for f in evidence.families if f.family_key == hits[0].family_key)
    assert len(family.versions) >= 2 and all(v.complete for v in family.versions)


def test_pdf_passages_carry_page_numbers(answerer):
    evidence = answerer.gather_evidence("How soon must a customer report a product damaged on delivery?")
    (hit,) = _find(evidence, "VoltKart_Return_Policy_2024-04-01.pdf", "4. Damaged on Delivery")
    assert hit.chunk.page == 1 and "48 hours" in hit.chunk.text
