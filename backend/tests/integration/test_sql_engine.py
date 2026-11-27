"""SQL engine against real Postgres: executor security, business rules, self-correction.

The LLM is replaced by a scripted fake here, so these tests are deterministic and fast; the real
model is exercised in tests/evaluation (RUN_LLM_TESTS=1).
"""

import json

import pytest

from app.core.config import get_settings
from app.db.session import get_readonly_engine
from app.services.sql_engine.business_rules import find_business_rules
from app.services.sql_engine.catalog import load_catalog
from app.services.sql_engine.engine import SqlQueryEngine
from app.services.sql_engine.executor import SqlExecutionError, execute_readonly
from app.services.sql_engine.validator import ValidatedSql
from tests.fakes import ScriptedLLM

pytestmark = pytest.mark.db

STORES = b"store_id,store_name,region\nS1,Alpha,North\nS2,Beta,South\n"
ORDERS = (
    b"order_id,store_id,order_status,amount\n"
    b"O1,S1,Delivered,100.50\nO2,S1,Cancelled,999\nO3,S2,Delivered,40\n"
)
DICTIONARY = (
    b"# Data Dictionary\n\n## Definitions\n\n"
    b"- Revenue = sum of amount for orders with order_status = Delivered. Cancelled orders are not revenue.\n"
)
POLICY = (
    b"Returns Policy\nDocument Date: 2025-01-01\n\nRevenue and returns are handled by each store manager.\n"
)


@pytest.fixture()
def loaded(db_session, ingestion):
    for name, data in [
        ("stores.csv", STORES),
        ("orders.csv", ORDERS),
        ("dictionary.md", DICTIONARY),
        ("policy.txt", POLICY),
    ]:
        assert ingestion.ingest(name, data).file.status == "ready"
    return db_session


def _raw(sql: str, cap: int = 200) -> ValidatedSql:
    """Bypass the validator on purpose: the executor must be safe on its own."""
    return ValidatedSql(sql=sql, tables=["orders"], row_cap=cap)


# ------------------------------------------------------------------ executor (defence layer 2)


def test_executor_returns_exact_rows(loaded):
    res = execute_readonly(
        get_readonly_engine(),
        _raw(
            "SELECT store_id, sum(amount) AS total FROM orders WHERE order_status = 'Delivered' "
            "GROUP BY 1 ORDER BY 1"
        ),
        get_settings(),
    )
    assert res.columns == ["store_id", "total"]
    assert [[r[0], str(r[1])] for r in res.rows] == [["S1", "100.50"], ["S2", "40"]]


def test_executor_cannot_write_even_if_validator_is_bypassed(loaded):
    with pytest.raises(SqlExecutionError, match="read-only transaction"):
        execute_readonly(get_readonly_engine(), _raw("DELETE FROM orders"), get_settings())
    res = execute_readonly(get_readonly_engine(), _raw("SELECT count(*) FROM orders"), get_settings())
    assert res.rows == [[3]]


def test_executor_role_cannot_read_app_tables(loaded):
    with pytest.raises(SqlExecutionError, match="permission denied"):
        execute_readonly(get_readonly_engine(), _raw("SELECT * FROM public.files"), get_settings())


def test_executor_timeout_and_row_cap(loaded):
    fast = get_settings().model_copy(update={"sql_statement_timeout_ms": 300})
    with pytest.raises(SqlExecutionError, match="took longer"):
        execute_readonly(get_readonly_engine(), _raw("SELECT pg_sleep(3)"), fast)
    res = execute_readonly(
        get_readonly_engine(), _raw("SELECT * FROM generate_series(1, 50)", cap=10), get_settings()
    )
    assert len(res.rows) == 10 and res.truncated


# ------------------------------------------------------------------ catalog and business rules


def test_catalog_describes_types_values_and_joins(loaded):
    text = load_catalog(loaded).describe()
    assert "TABLE uploaded_data.orders" in text
    assert "order_status TEXT values: 'Cancelled', 'Delivered'" in text
    assert "amount NUMERIC" in text
    assert "orders.store_id = stores.store_id" in text


def test_business_rules_come_from_data_documentation_only(loaded):
    catalog = load_catalog(loaded)
    rules = find_business_rules(loaded, "What was the revenue by store?", catalog)
    # The dictionary names a column (order_status); the policy mentions "revenue" only in prose.
    assert [r.filename for r in rules] == ["dictionary.md"]
    assert "Cancelled orders are not revenue" in rules[0].text
    assert find_business_rules(loaded, "hello there", catalog) == []


# ------------------------------------------------------------------ engine with a scripted LLM


def _plan(sql=None, answerable=True, **kw):
    return {
        "answerable": answerable,
        "sql": sql,
        "tables": [],
        "explanation": "e",
        "assumptions": [],
        "reason": kw.get("reason"),
    }


def test_engine_self_corrects_after_database_error(loaded):
    llm = ScriptedLLM(
        _plan("SELECT store_id, sum(amt) FROM orders GROUP BY 1"),  # wrong column
        _plan(
            "SELECT s.store_name, sum(o.amount) AS revenue FROM orders o JOIN stores s "
            "ON s.store_id = o.store_id WHERE o.order_status = 'Delivered' GROUP BY 1 ORDER BY 2 DESC"
        ),
    )
    ans = SqlQueryEngine(loaded, llm=llm).answer("Revenue by store?")
    assert ans.status == "ok" and ans.attempts == 2
    assert [[r[0], str(r[1])] for r in ans.rows] == [["Alpha", "100.50"], ["Beta", "40"]]
    assert ans.tables == ["orders", "stores"]
    assert "uploaded_data.orders" in ans.sql  # the executed (qualified) SQL is what gets cited
    fix_prompt = llm.prompts[1][-1]["content"]
    assert 'column "amt" does not exist' in fix_prompt
    first_prompt = llm.prompts[0][1]["content"]
    assert "Cancelled orders are not revenue" in first_prompt  # business rule was supplied


def test_engine_rejects_unsafe_sql_and_retries(loaded):
    llm = ScriptedLLM(_plan("DELETE FROM orders"), _plan("SELECT count(*) AS n FROM orders"))
    ans = SqlQueryEngine(loaded, llm=llm).answer("How many orders?")
    assert ans.status == "ok" and ans.rows == [[3]]
    assert "Only SELECT" in llm.prompts[1][-1]["content"]


def test_engine_gives_up_after_max_attempts(loaded):
    bad = _plan("SELECT nope FROM orders")
    ans = SqlQueryEngine(loaded, llm=ScriptedLLM(bad, bad, bad)).answer("?")
    assert ans.status == "error" and ans.attempts == 3 and "nope" in ans.reason and ans.rows == []


def test_engine_reports_unanswerable(loaded):
    llm = ScriptedLLM(_plan(answerable=False, reason="No customer satisfaction data."))
    ans = SqlQueryEngine(loaded, llm=llm).answer("What is customer satisfaction?")
    assert ans.status == "cannot_answer" and ans.reason == "No customer satisfaction data."


def test_engine_without_tables(db_session):
    ans = SqlQueryEngine(db_session, llm=ScriptedLLM()).answer("Anything?")
    assert ans.status == "no_tables"


def test_sql_api_endpoint(loaded, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    plan = _plan("SELECT order_id, amount FROM orders WHERE order_status = 'Delivered' ORDER BY 1")
    monkeypatch.setattr("app.services.sql_engine.engine.LLMClient", lambda settings: ScriptedLLM(plan))
    body = TestClient(create_app()).post("/query/sql", json={"question": "Delivered orders?"}).json()
    assert body["status"] == "ok" and body["columns"] == ["order_id", "amount"]
    assert body["rows"] == [["O1", "100.50"], ["O3", "40"]]  # exact decimals as strings
    assert body["business_rules"][0]["filename"] == "dictionary.md"
    assert json.dumps(body)  # fully JSON-serializable
