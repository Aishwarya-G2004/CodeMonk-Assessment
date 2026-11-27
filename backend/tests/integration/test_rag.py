"""Retrieval, version resolution and the answer checks against Postgres (fake embedder + scripted LLM).

Synthetic documents are used on purpose: three dated versions of a leave policy where the newest
drops a topic, to prove the behaviour on files the system has never seen.
"""

import pytest

from app.core.config import get_settings
from app.services.rag.answerer import DocumentAnswerer
from tests.fakes import FakeEmbedder, ScriptedLLM

pytestmark = pytest.mark.db

V1 = b"""LEAVE POLICY
Document Date: 2023-01-01
Version: 1.0

Annual Leave
------------
Employees receive 18 days of annual leave.

Sick Leave
----------
Sick leave of 10 days per year; a medical certificate is required after 2 days.
"""
V2 = b"""LEAVE POLICY
Document Date: 2024-01-01
Version: 2.0

Annual Leave
------------
Employees receive 21 days of annual leave.

Sick Leave
----------
Sick leave of 12 days per year.
"""
V3 = b"""LEAVE POLICY
Document Date: 2025-01-01
Version: 3.0

Annual Leave
------------
Employees receive 24 days of annual leave.
"""
TRAVEL = b"""TRAVEL RULES
Document Date: 2025-03-01

Flights
-------
Economy class only for trips under six hours.
"""


@pytest.fixture()
def docs(db_session, ingestion):
    for name, data in [
        ("leave_v2.txt", V2),
        ("leave_v1.txt", V1),
        ("leave_v3.txt", V3),
        ("travel.txt", TRAVEL),
    ]:
        assert ingestion.ingest(name, data).file.status == "ready"
    return db_session


def _answerer(session, llm=None, **overrides):
    settings = get_settings().model_copy(update=overrides) if overrides else get_settings()
    return DocumentAnswerer(session, llm=llm or ScriptedLLM(), settings=settings, embedder=FakeEmbedder())


def test_evidence_has_every_version_newest_first_with_status(docs):
    ev = _answerer(docs).gather_evidence("How many days of sick leave do employees get?")
    leave = ev.families[0]
    assert leave.family_key == "leave policy"
    assert [(v.filename, v.status, v.complete) for v in leave.versions] == [
        ("leave_v3.txt", "latest", True),
        ("leave_v2.txt", "superseded", True),
        ("leave_v1.txt", "superseded", True),
    ]
    sections = {(i.version.filename, i.chunk.section) for i in leave.items}
    # The newest version has no sick-leave section; its whole text is shown so the absence is visible.
    assert ("leave_v3.txt", "Annual Leave") in sections
    assert ("leave_v2.txt", "Sick Leave") in sections and ("leave_v1.txt", "Sick Leave") in sections
    older = next(i for i in leave.items if i.version.filename == "leave_v2.txt")
    assert older.latest is not None and older.latest.filename == "leave_v3.txt"
    assert all(f.family_key != "travel rules" for f in ev.families)  # unrelated family dropped


def test_long_versions_use_best_and_keyword_sections(docs):
    ev = _answerer(docs, rag_full_document_max_chars=10, rag_chunks_per_version=1).gather_evidence(
        "Is a medical certificate required for sick leave?"
    )
    leave = ev.families[0]
    assert not any(v.complete for v in leave.versions)
    v1_sections = [i.chunk.section for i in leave.items if i.version.filename == "leave_v1.txt"]
    assert "Sick Leave" in v1_sections  # the keyword "certificate" pulled it in


def test_answer_citations_come_from_evidence_metadata(docs):
    llm = ScriptedLLM({"found": True, "answer": "24 days of annual leave [E2]."})
    ans = _answerer(docs, llm).answer("How much annual leave?")
    assert ans.status == "found" and ans.warnings == []
    (cit,) = ans.citations
    assert (cit.filename, cit.section, cit.version_status, cit.version_label) == (
        "leave_v3.txt",
        "Annual Leave",
        "latest",
        "3.0",
    )
    assert cit.document_date.isoformat() == "2025-01-01" and cit.date_label == "Document Date"
    prompt = llm.prompts[0][1]["content"]
    assert "LATEST version" in prompt and "SUPERSEDED" in prompt and "complete text shown" in prompt


def test_unknown_markers_removed_and_missing_citations_retried(docs):
    llm = ScriptedLLM(
        {"found": True, "answer": "Annual leave is 24 days."},  # no citation -> must retry
        {"found": True, "answer": "Annual leave is 24 days [E2] [E99]."},
    )
    ans = _answerer(docs, llm).answer("How much annual leave?")
    assert "[E99]" not in ans.answer and [c.id for c in ans.citations] == ["E2"]
    assert any("E99" in w for w in ans.warnings)
    assert "no [E#] citation markers" in llm.prompts[1][-1]["content"]


def test_invented_number_triggers_correction(docs):
    llm = ScriptedLLM(
        {"found": True, "answer": "Annual leave is 30 days [E2]."},  # 30 is not in the passage
        {"found": True, "answer": "Annual leave is 24 days [E2]."},
    )
    ans = _answerer(docs, llm).answer("How much annual leave?")
    assert "24 days" in ans.answer and ans.warnings == []
    assert "30" in llm.prompts[1][-1]["content"]


def test_number_still_wrong_after_retry_is_reported(docs):
    bad = {"found": True, "answer": "Annual leave is 30 days [E2]."}
    ans = _answerer(docs, ScriptedLLM(bad, bad)).answer("How much annual leave?")
    assert ans.warnings == ["unverified numbers: 30"]


def test_not_found_and_no_documents(docs, db_session):
    ans = _answerer(docs, ScriptedLLM({"found": False, "answer": "Not covered."})).answer("Pension plan?")
    assert ans.status == "not_found" and ans.citations == []


def test_no_documents_uploaded(db_session):
    assert _answerer(db_session).answer("Anything?").status == "no_documents"


def test_documents_api(docs, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    llm = ScriptedLLM({"found": True, "answer": "Sick leave was 12 days in the 2024-01-01 version [E5]."})
    monkeypatch.setattr("app.services.rag.answerer.LLMClient", lambda settings: llm)
    monkeypatch.setattr("app.services.rag.answerer.get_embedding_service", FakeEmbedder)
    body = TestClient(create_app()).post("/query/documents", json={"question": "Sick leave days?"}).json()
    assert body["status"] == "found"
    cit = body["citations"][0]
    assert cit["filename"] == "leave_v2.txt" and cit["version_status"] == "superseded"
    assert cit["latest_filename"] == "leave_v3.txt" and cit["latest_date"] == "2025-01-01"


def test_older_version_without_its_date_is_sent_back(docs):
    llm = ScriptedLLM(
        {"found": True, "answer": "Sick leave is 12 days [E5]."},  # E5 = 2024-01-01 version, date not stated
        {
            "found": True,
            "answer": "Per the 2024-01-01 version, sick leave is 12 days [E5]; "
            "the 2025-01-01 version does not address sick leave.",
        },
    )
    ans = _answerer(docs, llm).answer("How many days of sick leave?")
    assert "2024-01-01" in ans.answer and ans.warnings == []
    assert (
        "older version" in llm.prompts[1][-1]["content"] and "leave_v2.txt" in llm.prompts[1][-1]["content"]
    )


def test_version_note_appended_when_model_never_names_the_older_version(docs):
    unnamed = {"found": True, "answer": "Sick leave is 12 days [E5]."}
    ans = _answerer(docs, ScriptedLLM(unnamed, unnamed)).answer("How many days of sick leave?")
    assert ans.answer.startswith("Sick leave is 12 days [E5].")
    assert "older version of the document, leave_v2.txt (Document Date 2024-01-01)" in ans.answer
    assert "latest version is dated 2025-01-01 (leave_v3.txt)" in ans.answer
    assert ans.warnings == []
