"""Assignment table questions through the REAL model, checked against independent ground truth.

Run with:  RUN_LLM_TESTS=1 pytest tests/evaluation -v
Ground truth: docs/DATA_FINDINGS.md section 4 (computed from the raw CSVs with Python/SQLite).
Q2 is phrased standalone here; the memory-dependent follow-up wording is tested in Phase 6.
"""

from decimal import Decimal

import pytest

pytestmark = [pytest.mark.db, pytest.mark.llm, pytest.mark.evaluation]


@pytest.fixture(scope="module")
def engine(test_database_url, tmp_path_factory, sample_bundle):
    """Ingest the whole bundle (incl. DATA_DICTIONARY.md) once for all questions in this module."""
    import os

    from app.core import config
    from app.db.session import _session_factory
    from app.services.ingestion.pipeline import IngestionService
    from app.services.sql_engine.engine import SqlQueryEngine
    from app.services.storage.local import get_storage
    from tests.conftest import reset_app_data

    os.environ["STORAGE_LOCAL_DIR"] = str(tmp_path_factory.mktemp("storage"))
    config.get_settings.cache_clear()
    session = _session_factory()()
    service = IngestionService(session, get_storage(), config.get_settings())
    for path in sorted(sample_bundle.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".csv", ".pdf", ".docx", ".txt", ".md"}:
            assert service.ingest(path.name, path.read_bytes()).file.status == "ready"
    yield SqlQueryEngine(session)
    session.close()
    reset_app_data()
    os.environ.pop("STORAGE_LOCAL_DIR", None)
    config.get_settings.cache_clear()


def _col(ans, *candidates):
    for i, c in enumerate(ans.columns):
        if any(k in c.lower() for k in candidates):
            return i
    raise AssertionError(f"none of {candidates} in {ans.columns}")


def _money(v) -> Decimal:
    return Decimal(str(v)).quantize(Decimal("0.01"))


def test_q1_highest_revenue_store_2025(engine):
    a = engine.answer("Which store had the highest revenue in 2025, and who manages it?")
    assert a.status == "ok", a.reason
    top = a.rows[0]
    assert "VoltKart Connaught Place" in top and "Vikram Sethi" in top
    assert _money(top[_col(a, "revenue", "total", "sales")]) == Decimal("5839148.75")
    assert any(r.filename == "DATA_DICTIONARY.md" for r in a.rules)  # revenue rule applied and citable


def test_q2_top_customers_at_that_store(engine):
    a = engine.answer("Who were the top 3 customers by spend at VoltKart Connaught Place in 2025?")
    assert a.status == "ok", a.reason
    name, spend = _col(a, "name"), _col(a, "spend", "total", "revenue", "amount")
    assert [(r[name], _money(r[spend])) for r in a.rows[:3]] == [
        ("Aarav Kulkarni", Decimal("815723.40")),
        ("Ishaan Sharma", Decimal("609659.80")),
        ("Varun Mishra", Decimal("437761.95")),
    ]


def test_q3_most_returned_product_and_reason(engine):
    a = engine.answer("Which product was returned most often, and what is its most common return reason?")
    assert a.status == "ok", a.reason
    top = a.rows[0]
    assert "Nexora X12 Pro" in top and "Not as described" in top
    assert 9 in [int(v) for v in top if isinstance(v, (int, Decimal))]


def test_q4_platinum_bengaluru_laptop_q1_2026(engine):
    a = engine.answer(
        "How many Platinum customers whose home city is Bengaluru bought a laptop in Q1 2026? Name them."
    )
    assert a.status == "ok", a.reason
    names = {r[_col(a, "name")] for r in a.rows}
    assert names == {"Kabir Kapoor"}


def test_q5_refunds_by_region(engine):
    a = engine.answer("What is the total refund amount by region?")
    assert a.status == "ok", a.reason
    region, amount = _col(a, "region"), _col(a, "refund", "total", "amount")
    assert {r[region]: _money(r[amount]) for r in a.rows} == {
        "South": Decimal("916002.70"),
        "West": Decimal("569024.40"),
        "East": Decimal("329242.20"),
        "North": Decimal("141624.95"),
    }


def test_q15_chart_data_revenue_by_category_2025(engine):
    a = engine.answer("Show a bar chart of total revenue by product category for 2025.")
    assert a.status == "ok", a.reason
    cat, rev = _col(a, "category"), _col(a, "revenue", "total", "sales")
    assert {r[cat]: _money(r[rev]) for r in a.rows} == {
        "Laptops": Decimal("11152212.55"),
        "Smartphones": Decimal("10477358.05"),
        "Televisions": Decimal("3211720.10"),
        "Audio": Decimal("2941398.10"),
        "Wearables": Decimal("1771286.65"),
        "Accessories": Decimal("504780.40"),
    }


def test_q16_chart_data_smartphone_units_per_month_2025(engine):
    a = engine.answer("Show a line chart of smartphone units sold per month in 2025.")
    assert a.status == "ok", a.reason
    units = [int(r[_col(a, "unit", "quantity", "sold")]) for r in a.rows]
    # "Sold" is read either as Delivered orders or as all orders; both are exact, the app states which.
    assert units in (
        [16, 23, 19, 16, 23, 16, 19, 20, 23, 18, 21, 20],  # Delivered only
        [16, 24, 20, 18, 24, 18, 20, 22, 24, 19, 22, 22],  # including cancelled
    )


def test_unanswerable_question_is_refused(engine):
    a = engine.answer("What is the average customer satisfaction score per store?")
    assert a.status == "cannot_answer", (a.sql, a.rows[:3])
