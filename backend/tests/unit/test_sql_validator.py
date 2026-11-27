"""The SQL validator: accept real analytics queries, reject anything that could write or escape."""

import pytest

from app.services.sql_engine.validator import SqlValidationError, validate_sql

TABLES = {"orders", "order_items", "stores", "customers"}


def ok(sql: str, cap: int = 200):
    return validate_sql(sql, allowed_tables=TABLES, schema="uploaded_data", row_cap=cap)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM orders",
        "SELECT s.store_name, SUM(i.quantity * i.unit_price_inr * (1 - i.discount_pct / 100.0)) AS revenue "
        "FROM uploaded_data.orders o JOIN uploaded_data.order_items i ON o.order_id = i.order_id "
        "JOIN uploaded_data.stores s ON s.store_id = o.store_id WHERE o.order_status = 'Delivered' "
        "AND o.order_date >= DATE '2025-01-01' AND o.order_date < DATE '2026-01-01' "
        "GROUP BY 1 ORDER BY 2 DESC LIMIT 3",
        "WITH t AS (SELECT store_id, COUNT(*) AS n FROM orders GROUP BY 1) SELECT * FROM t ORDER BY n DESC",
        "SELECT store_id FROM orders UNION SELECT store_id FROM stores",
        "SELECT to_char(m, 'YYYY-MM') FROM generate_series(DATE '2025-01-01', DATE '2025-12-01', "
        "INTERVAL '1 month') AS m LEFT JOIN orders ON date_trunc('month', order_date) = m",
        "SELECT * FROM customers WHERE full_name ILIKE '%kapoor%';",  # trailing semicolon + % literal
        "SELECT extract(quarter FROM order_date) AS q, count(*) FROM orders GROUP BY 1",
    ],
)
def test_accepts_read_only_analytics(sql):
    v = ok(sql)
    assert v.tables and set(v.tables) <= TABLES
    assert "uploaded_data." in v.sql  # tables are always schema-qualified


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("DELETE FROM orders", "Only SELECT"),
        ("UPDATE orders SET store_id = 'S1'", "Only SELECT"),
        ("DROP TABLE orders", "Only SELECT"),
        ("SELECT 1; DROP TABLE orders", "Exactly one"),
        ("WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d", "Delete is not allowed"),
        ("SELECT * INTO stolen FROM orders", "Into is not allowed"),
        ("SELECT * FROM orders FOR UPDATE", "Lock is not allowed"),
        ("COPY orders TO '/tmp/x'", "Only SELECT"),
        ("SET ROLE postgres", "Only SELECT"),
        ("SELECT pg_sleep(30) FROM orders", "pg_sleep"),
        ("SELECT pg_read_file('/etc/passwd') FROM orders", "pg_read_file"),
        ("SELECT set_config('role', 'postgres', false) FROM orders", "set_config"),
        ("SELECT current_setting('is_superuser') FROM orders", "current_setting"),
        ("SELECT * FROM pg_catalog.pg_user", "Only tables in the uploaded_data schema"),
        ("SELECT * FROM public.chat_messages", "Only tables in the uploaded_data schema"),
        ("SELECT * FROM information_schema.tables", "Only tables in the uploaded_data schema"),
        ("SELECT * FROM chat_messages", "Unknown table 'chat_messages'"),
        ("SELECT * FROM otherdb.uploaded_data.orders", "Cross-database"),
        ("SELECT * FROM dblink('host=x', 'select 1') AS t(a int)", "not allowed"),
        ("SELECT 1", "at least one uploaded table"),
        ("", "empty"),
        ("SELEC * FRM orders", "could not be parsed|Only SELECT"),
        ("SELECT * FROM orders WHERE (", "could not be parsed"),
    ],
)
def test_rejects_unsafe_or_invalid(sql, message):
    with pytest.raises(SqlValidationError, match=message):
        ok(sql)


def test_row_cap_added_or_tightened_but_small_limits_kept():
    assert "LIMIT 201" in ok("SELECT * FROM orders").sql
    assert "LIMIT 201" in ok("SELECT * FROM orders LIMIT 100000").sql
    assert "LIMIT 5" in ok("SELECT * FROM orders LIMIT 5").sql
    assert "LIMIT 11" in ok("SELECT * FROM orders", cap=10).sql


def test_cte_named_like_a_real_table_is_still_checked():
    # A CTE may shadow a name, but real tables inside it must still be allowed tables.
    with pytest.raises(SqlValidationError, match="Unknown table 'secrets'"):
        ok("WITH orders AS (SELECT * FROM secrets) SELECT * FROM orders")
