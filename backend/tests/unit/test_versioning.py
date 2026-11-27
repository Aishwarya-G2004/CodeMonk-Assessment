"""Version classification and answer-verification helpers (no database, no model)."""

import uuid
from datetime import date, datetime
from types import SimpleNamespace

from app.services.rag.answerer import cited_ids, normalize_markers, ungrounded_numbers
from app.services.versioning.resolver import EvidenceItem, VersionInfo, classify_versions

TODAY = date(2026, 11, 27)


def _doc(d: date | None, name: str, created: int = 0):
    doc = SimpleNamespace(
        id=uuid.uuid4(),
        document_date=d,
        created_at=datetime(2026, 1, 1, 0, 0, created),
        title="Policy",
        date_label="Document Date" if d else None,
        version_label=None,
    )
    return doc, SimpleNamespace(original_filename=name)


def _statuses(*docs):
    return [(v.filename, v.status) for v in classify_versions(list(docs), TODAY)]


def test_newest_dated_version_is_latest_regardless_of_upload_order():
    assert _statuses(
        _doc(date(2024, 4, 1), "v1"), _doc(date(2025, 9, 1), "v3"), _doc(date(2025, 1, 15), "v2")
    ) == [("v3", "latest"), ("v2", "superseded"), ("v1", "superseded")]


def test_future_dated_version_is_not_yet_effective():
    assert _statuses(
        _doc(date(2027, 1, 1), "next"), _doc(date(2026, 2, 1), "now"), _doc(date(2024, 7, 1), "old")
    ) == [("next", "not_yet_effective"), ("now", "latest"), ("old", "superseded")]


def test_undated_and_single_versions():
    assert _statuses(_doc(None, "nodate"), _doc(date(2025, 1, 1), "dated")) == [
        ("dated", "latest"),
        ("nodate", "undated"),
    ]
    assert _statuses(_doc(None, "only")) == [("only", "only_version")]


def test_markers_normalized_and_collected():
    text = normalize_markers("Gold is 30 days [E1, E3]. Refund 5 days [E2][E1].")
    assert text == "Gold is 30 days [E1][E3]. Refund 5 days [E2][E1]."
    assert cited_ids(text) == ["E1", "E3", "E2"]


def _item(text: str, d: date, version: str | None = None) -> EvidenceItem:
    chunk = SimpleNamespace(text=text, filename=f"Policy_{d.isoformat()}.txt")
    v = VersionInfo(uuid.uuid4(), chunk.filename, "Policy", d, "Document Date", version, "latest")
    return EvidenceItem(id="E1", chunk=chunk, version=v, family_key="policy", latest=None)  # type: ignore[arg-type]


def test_numbers_must_come_from_cited_passages():
    item = _item("Gold members: 30 days. Refunds within 5 business days.", date(2025, 9, 1), "3.0")
    assert (
        ungrounded_numbers("Gold: **30 days** [E1]; refunds in 5 business days [E1].", [item], "q") == set()
    )
    # Dates and versions from the passage metadata are allowed.
    assert ungrounded_numbers("Per the 2025-09-01 version (v3.0) [E1].", [item], "q") == set()
    # A number that appears nowhere in the evidence is caught.
    assert ungrounded_numbers("Gold: 45 days [E1].", [item], "q") == {"45"}
    # Numbers echoed from the question are fine.
    assert ungrounded_numbers("Order O00174 is 12 days old.", [item], "order O00174, 12 days") == set()


def test_older_version_must_be_named_by_date():
    from app.services.rag.answerer import mentions_date, older_versions_not_named

    old = _item("Report damage within 48 hours.", date(2024, 4, 1))
    old.version.status = "superseded"
    assert older_versions_not_named("Report within 48 hours [E1].", [old]) == [old]
    assert older_versions_not_named("Per the 2024-04-01 version, within 48 hours [E1].", [old]) == []
    assert mentions_date("the April 2024 policy", date(2024, 4, 1))
    assert mentions_date("the 2024 policy", date(2024, 4, 1))
    current = _item("Gold: 30 days.", date(2025, 9, 1))  # latest versions need no date
    assert older_versions_not_named("Gold: 30 days [E1].", [current]) == []


def test_bare_year_does_not_name_a_version_when_another_shares_it():
    from app.services.rag.answerer import older_versions_not_named

    old = _item("Reports to: Ananya Rao", date(2025, 3, 10))
    old.version.status = "superseded"
    newer = _item("Location: Bengaluru", date(2025, 10, 20))
    old.latest = newer.version
    # "2025" only identifies the newer version here, so the older one is still unnamed (the real Q11 slip).
    answer = "Ananya Rao [E1]. The 2025-10-20 version does not mention a reporting line."
    assert older_versions_not_named(answer, [old], [old, newer]) == [old]
    assert older_versions_not_named("Per the March 2025 version, Ananya Rao [E1].", [old], [old, newer]) == []
    assert older_versions_not_named("Per the 10 March 2025 JD, Ananya Rao [E1].", [old], [old, newer]) == []
