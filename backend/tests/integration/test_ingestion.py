"""Ingestion end to end against PostgreSQL: the full sample bundle plus edge cases.

Expected numbers come from docs/DATA_FINDINGS.md (computed independently from the raw CSVs).
"""

import hashlib
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text

from app.models import DataTable, Document, DocumentChunk, File, TableRelationship

pytestmark = pytest.mark.db

ROW_COUNTS = {
    "stores": 8,
    "customers": 140,
    "products": 22,
    "orders": 900,
    "order_items": 1329,
    "returns": 64,
}
EXPECTED_FKS = {
    ("orders", "customer_id", "customers", "customer_id"),
    ("orders", "store_id", "stores", "store_id"),
    ("order_items", "order_id", "orders", "order_id"),
    ("order_items", "product_id", "products", "product_id"),
    ("returns", "order_item_id", "order_items", "order_item_id"),
}


def ingest_bundle(ingestion, bundle):
    results = {}
    for path in sorted((bundle / "tables").glob("*.csv")) + sorted((bundle / "documents").iterdir()):
        results[path.name] = ingestion.ingest(path.name, path.read_bytes())
    return results


def fk_set(session):
    names = {t.id: t.name for t in session.scalars(select(DataTable))}
    return {
        (names[r.child_table_id], r.child_column, names[r.parent_table_id], r.parent_column)
        for r in session.scalars(select(TableRelationship))
    }


def q(session, sql: str):
    return session.execute(text(sql)).all()


def test_full_sample_bundle(db_session, ingestion, sample_bundle, storage_dir):
    results = ingest_bundle(ingestion, sample_bundle)
    assert all(r.file.status == "ready" and not r.duplicate for r in results.values()), {
        k: r.file.error for k, r in results.items() if r.file.status != "ready"
    }

    # Tables: names, row counts, primary keys, exact relationships (no extras).
    tables = {t.name: t for t in db_session.scalars(select(DataTable))}
    assert {n: t.row_count for n, t in tables.items()} == ROW_COUNTS
    assert {n: t.primary_key for n, t in tables.items()} == {n: f"{n.rstrip('s')}_id" for n in ROW_COUNTS} | {
        "order_items": "order_item_id"
    }
    assert fk_set(db_session) == EXPECTED_FKS
    assert all(r.match_ratio == 1.0 for r in db_session.scalars(select(TableRelationship)))

    # Types are real SQL types: exact money, real dates.
    types = dict(
        q(
            db_session,
            """select table_name||'.'||column_name, data_type from information_schema.columns
                                  where table_schema = 'uploaded_data'""",
        )
    )
    assert types["returns.refund_amount_inr"] == "numeric"
    assert types["orders.order_date"] == "date"
    assert types["order_items.quantity"] == "bigint"

    # Q1: highest-revenue store in 2025 (3-table join) -- exact to the paisa.
    top = q(
        db_session,
        """
        select s.store_name, s.store_manager,
               sum(i.quantity * i.unit_price_inr * (1 - i.discount_pct / 100.0))
        from uploaded_data.orders o join uploaded_data.order_items i using (order_id)
        join uploaded_data.stores s using (store_id)
        where o.order_status = 'Delivered' and o.order_date between '2025-01-01' and '2025-12-31'
        group by 1, 2 order by 3 desc limit 1""",
    )[0]
    assert (top[0], top[1], round(top[2], 2)) == (
        "VoltKart Connaught Place",
        "Vikram Sethi",
        Decimal("5839148.75"),
    )

    # Q5: refunds by region (4-table join).
    by_region = dict(
        q(
            db_session,
            """
        select s.region, sum(r.refund_amount_inr) from uploaded_data.returns r
        join uploaded_data.order_items i using (order_item_id) join uploaded_data.orders o using (order_id)
        join uploaded_data.stores s using (store_id) group by 1""",
        )
    )
    assert by_region == {
        "South": Decimal("916002.70"),
        "West": Decimal("569024.40"),
        "East": Decimal("329242.20"),
        "North": Decimal("141624.95"),
    }

    # Documents: four families with the right version counts and dates.
    docs = list(db_session.scalars(select(Document)))
    families: dict[str, list] = {}
    for d in docs:
        families.setdefault(d.family_key, []).append(d.document_date.isoformat())
    assert {k: sorted(v) for k, v in families.items()} == {
        "voltkart return refund policy": ["2024-04-01", "2025-01-15", "2025-09-01"],
        "job description machine learning engineer": ["2025-03-10", "2025-10-20"],
        "voltcare extended warranty terms": ["2024-07-01", "2026-02-01"],
        "store operations notice winter": ["2025-11-05"],
    }
    assert all(d.date_source == "body" for d in docs)

    # A specific, citable chunk: the 48-hour rule exists only in the 2024 PDF, page 1, section 4.
    hits = q(
        db_session,
        """
        select f.original_filename, c.page_number, c.section from document_chunks c
        join documents d on d.id = c.document_id join files f on f.id = d.file_id
        where c.text ilike '%48 hours%'""",
    )
    assert hits == [("VoltKart_Return_Policy_2024-04-01.pdf", 1, "4. Damaged on Delivery")]
    # DOCX/TXT have no fixed pages; they are cited by section instead.
    earbuds = q(
        db_session,
        """
        select f.original_filename, c.page_number, c.section from document_chunks c
        join documents d on d.id = c.document_id join files f on f.id = d.file_id
        where c.text ilike '%earbuds%'""",
    )
    assert earbuds == [("VoltKart_Return_Policy_2025-01-15.docx", None, "5. Non-Returnable Items")]

    # Originals are stored on disk byte-for-byte.
    for path in (sample_bundle / "tables").glob("*.csv"):
        f = results[path.name].file
        stored = (storage_dir / f.storage_key).read_bytes()
        assert hashlib.sha256(stored).hexdigest() == f.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


def test_reupload_is_detected_as_duplicate(db_session, ingestion, sample_bundle):
    data = (sample_bundle / "tables" / "stores.csv").read_bytes()
    first = ingestion.ingest("stores.csv", data)
    again = ingestion.ingest("renamed_copy.csv", data)
    assert again.duplicate and again.file.id == first.file.id
    assert db_session.scalar(select(func.count()).select_from(File)) == 1
    assert db_session.scalar(select(func.count()).select_from(DataTable)) == 1


def test_new_version_of_a_table_replaces_the_old_one(db_session, ingestion, storage_dir):
    old = ingestion.ingest("stores.csv", b"store_id,city\nS1,Pune\nS2,Delhi\n").file
    ingestion.ingest("orders.csv", b"order_id,store_id\nO1,S1\nO2,S2\n")
    assert ("orders", "store_id", "stores", "store_id") in fk_set(db_session)

    new = ingestion.ingest("stores.csv", b"store_id,city\nS1,Pune\nS2,Delhi\nS3,Goa\n")
    assert new.replaced_tables == ["stores"]
    assert db_session.get(File, old.id) is None
    assert not (storage_dir / old.storage_key).exists()  # replaced original cleaned up
    assert q(db_session, "select count(*) from uploaded_data.stores") == [(3,)]
    assert ("orders", "store_id", "stores", "store_id") in fk_set(db_session)  # recomputed


def test_bad_join_keys_are_not_linked(db_session, ingestion):
    ingestion.ingest("customers.csv", b"customer_id,name\nC1,A\nC2,B\n")
    # Most customer_ids here do not exist in customers: names match, data does not.
    ingestion.ingest("orders.csv", b"order_id,customer_id\nO1,C1\nO2,X9\nO3,X8\nO4,X7\n")
    assert fk_set(db_session) == set()


def test_corrupt_file_is_marked_failed_without_partial_rows(db_session, ingestion, storage_dir):
    res = ingestion.ingest("broken.pdf", b"%PDF-1.4\nthis is not really a pdf")
    assert res.file.status == "failed"
    assert "PDF" in res.file.error
    assert db_session.scalar(select(func.count()).select_from(Document)) == 0
    assert db_session.scalar(select(func.count()).select_from(DocumentChunk)) == 0
    assert (storage_dir / res.file.storage_key).exists()  # original kept for inspection


def test_failed_csv_leaves_no_table_and_can_be_retried(db_session, ingestion, monkeypatch):
    import app.services.ingestion.pipeline as pipeline

    real_load = pipeline.load_csv

    def crash_after_create(session, file, data):
        real_load(session, file, data)  # CREATE TABLE + COPY + catalog rows happen...
        raise RuntimeError("simulated crash")  # ...then processing dies

    data = b"item_id,qty\nI1,2\n"
    with monkeypatch.context() as m:
        m.setattr(pipeline, "load_csv", crash_after_create)
        failed = ingestion.ingest("items.csv", data)
    assert failed.file.status == "failed"
    assert failed.file.error == "Processing failed due to an internal error."  # no internals leaked
    # Transactional DDL: the table and its catalog row were rolled back together with the failure.
    assert q(db_session, "select to_regclass('uploaded_data.items')") == [(None,)]
    assert db_session.scalar(select(func.count()).select_from(DataTable)) == 0

    retried = ingestion.ingest("items.csv", data)  # same bytes: retried, not reported as duplicate
    assert retried.file.status == "ready" and not retried.duplicate
    assert q(db_session, "select count(*) from uploaded_data.items") == [(1,)]


def test_versions_with_different_filenames_join_one_family(db_session, ingestion):
    ingestion.ingest("leave-2024.txt", b"LEAVE POLICY\nDocument Date: 2024-01-01\n\nStaff get 18 days.\n")
    ingestion.ingest(
        "hr_doc_final.txt", b"Leave Policy (Revised)\nDocument Date: 2025-06-01\n\nStaff get 21 days.\n"
    )
    ingestion.ingest("other.txt", b"Travel Policy\nDocument Date: 2025-06-01\n\nEconomy class only.\n")
    families = dict(q(db_session, "select family_key, count(*) from documents group by 1"))
    assert families == {"leave policy": 2, "travel policy": 1}


def test_delete_csv_drops_table_and_relationships(db_session, ingestion, storage_dir):
    from app.services.ingestion.files import delete_file
    from app.services.storage.local import get_storage

    parent = ingestion.ingest("stores.csv", b"store_id,city\nS1,Pune\n").file
    ingestion.ingest("orders.csv", b"order_id,store_id\nO1,S1\n")
    assert fk_set(db_session)

    delete_file(db_session, get_storage(), parent.id)
    assert q(db_session, "select to_regclass('uploaded_data.stores')") == [(None,)]
    assert fk_set(db_session) == set()
    assert not (storage_dir / parent.storage_key).exists()
