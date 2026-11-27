"""The /files API: multi-file upload with per-file outcomes, listing, download, delete."""

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.db


@pytest.fixture()
def api(db_session, monkeypatch) -> TestClient:  # db_session: test DB + temp storage + cleanup
    from app.main import create_app
    from tests.fakes import FakeEmbedder

    monkeypatch.setattr("app.services.documents.processor.get_embedding_service", FakeEmbedder)
    return TestClient(create_app())


def test_upload_list_download_delete(api, sample_bundle):
    pdf = sample_bundle / "documents" / "VoltKart_Return_Policy_2024-04-01.pdf"
    csv = sample_bundle / "tables" / "stores.csv"
    resp = api.post(
        "/files",
        files=[
            ("files", (csv.name, csv.read_bytes(), "text/csv")),
            ("files", (pdf.name, pdf.read_bytes(), "application/pdf")),
            ("files", ("virus.exe", b"MZ...", "application/octet-stream")),
            ("files", (csv.name, csv.read_bytes(), "text/csv")),  # same file twice in one request
        ],
    )
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert [r["outcome"] for r in results] == ["ingested", "ingested", "rejected", "duplicate"]
    assert "not a supported file type" in results[2]["message"]
    table = results[0]["file"]["table"]
    assert (table["name"], table["row_count"], table["primary_key"]) == ("stores", 8, "store_id")
    doc = results[1]["file"]["document"]
    assert (doc["document_date"], doc["date_label"], doc["version_label"]) == (
        "2024-04-01",
        "Document Date",
        "1.0",
    )
    assert "4. Damaged on Delivery" in doc["sections"]

    listed = api.get("/files").json()
    assert [f["original_filename"] for f in listed] == [csv.name, pdf.name]
    assert all(f["status"] == "ready" for f in listed)

    file_id = listed[1]["id"]
    dl = api.get(f"/files/{file_id}/download")
    assert dl.status_code == 200 and dl.content == pdf.read_bytes()
    assert dl.headers["content-type"] == "application/pdf"

    assert api.delete(f"/files/{file_id}").status_code == 204
    missing = api.get(f"/files/{file_id}")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"
    assert len(api.get("/files").json()) == 1


def test_relationships_are_reported_on_tables(api):
    api.post("/files", files=[("files", ("stores.csv", b"store_id,city\nS1,Pune\n", "text/csv"))])
    api.post("/files", files=[("files", ("orders.csv", b"order_id,store_id\nO1,S1\n", "text/csv"))])
    orders = next(f for f in api.get("/files").json() if f["original_filename"] == "orders.csv")
    assert orders["table"]["relationships"] == [
        {
            "column": "store_id",
            "references_table": "stores",
            "references_column": "store_id",
            "match_ratio": 1.0,
        }
    ]


def test_failed_file_is_listed_with_its_error(api):
    resp = api.post("/files", files=[("files", ("bad.pdf", b"%PDF-1.4 garbage", "application/pdf"))])
    result = resp.json()["results"][0]
    assert result["outcome"] == "failed" and "PDF" in result["message"]
    assert api.get("/files").json()[0]["status"] == "failed"


def test_oversized_upload_rejected(api, monkeypatch):
    from app.core import config

    with monkeypatch.context() as m:
        m.setenv("MAX_UPLOAD_MB", "1")
        config.get_settings.cache_clear()
        resp = api.post("/files", files=[("files", ("big.txt", b"a" * (1024 * 1024 + 10), "text/plain"))])
    config.get_settings.cache_clear()
    result = resp.json()["results"][0]
    assert result["outcome"] == "rejected" and "1 MB" in result["message"]
