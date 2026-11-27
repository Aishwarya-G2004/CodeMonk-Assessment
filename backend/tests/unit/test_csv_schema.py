"""CSV parsing, type inference, naming and primary-key detection (no database)."""

import pytest

from app.core.errors import UnsupportedFileError
from app.services.csv_processing.naming import singular, table_name_from_filename, unique_identifiers
from app.services.csv_processing.schema import detect_primary_key, infer_type, parse_csv


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["1", "22", "-3"], "integer"),
        (["2848.1", "6998.0", "5"], "numeric"),
        (["007", "012"], "text"),  # leading zeros = codes, not numbers
        (["2025-01-02", "2026-06-30"], "date"),
        (["2025-13-01"], "text"),  # looks like a date but is not one
        (["2025-01-02T10:00:00", "2025-01-02 11:30"], "timestamp"),
        (["Yes", "no", "YES"], "boolean"),
        (["S01", "S02"], "text"),
        ([], "text"),
        (["99999999999999999999"], "numeric"),  # too big for BIGINT, still exact
    ],
)
def test_infer_type(values, expected):
    assert infer_type(values) == expected


def test_parse_csv_profiles_columns():
    data = (
        b"\xef\xbb\xbfproduct_id,Product Name,list_price_inr,launch_date,notes\n"
        b'P009,"Kestrel Vision 43"" 4K TV",32999,2024-08-19,\n'
        b"P010, Kestrel 55 ,49999,2023-03-01,new\n"
    )
    parsed = parse_csv(data, "products.csv")
    cols = {c.name: c for c in parsed.columns}
    assert list(cols) == ["product_id", "product_name", "list_price_inr", "launch_date", "notes"]
    assert cols["product_name"].original_name == "Product Name"
    assert parsed.rows[0][1] == 'Kestrel Vision 43" 4K TV'  # escaped quote preserved
    assert parsed.rows[1][1] == "Kestrel 55"  # whitespace trimmed
    assert cols["list_price_inr"].type == "integer"
    assert cols["launch_date"].type == "date"
    assert cols["launch_date"].min_value == "2023-03-01"
    assert cols["notes"].nullable and cols["notes"].null_count == 1
    assert parsed.rows[0][4] is None  # empty -> NULL
    assert cols["product_id"].unique


def test_parse_csv_semicolon_delimiter_and_enum_values():
    data = b"id;tier\n1;Gold\n2;Silver\n3;Gold\n"
    parsed = parse_csv(data, "t.csv")
    assert parsed.delimiter == ";"
    tier = parsed.columns[1]
    assert tier.enum_values == ["Gold", "Silver"]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"a,b\n", "no data rows"),
        (b"   \n", "empty"),
    ],
)
def test_parse_csv_rejects_unusable_files(data, message):
    with pytest.raises(UnsupportedFileError, match=message):
        parse_csv(data, "x.csv")


def test_identifiers_are_safe_and_unique():
    assert unique_identifiers(["Order Date", "order-date", "Order", "1st Value", "", "camelCase"]) == [
        "order_date",
        "order_date_2",
        "order_col",  # SQL keyword avoided
        "col_1st_value",
        "col_5",
        "camel_case",
    ]
    assert table_name_from_filename("Order Items (2025).csv") == "order_items_2025"
    assert table_name_from_filename("select.csv") == "select_table"


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("customers", "customer"),
        ("categories", "category"),
        ("addresses", "address"),
        ("status", "statu"),
        ("glass", "glass"),
        ("order_items", "order_item"),
    ],
)
def test_singular(word, expected):
    # "status" -> "statu" documents the naive rule's limit; it only affects the "<table>_id" FK naming rule.
    assert singular(word) == expected


def test_primary_key_detection():
    def cols(text: str):
        return parse_csv(text.encode(), "t.csv").columns

    assert detect_primary_key(cols("order_id,customer_id\nO1,C1\nO2,C1\n"), "orders") == "order_id"
    assert detect_primary_key(cols("id,name\n1,a\n2,b\n"), "things") == "id"
    # The first unique id-like column wins when the table-specific name is absent.
    assert detect_primary_key(cols("code_key,x\nA,1\nB,1\n"), "t") == "code_key"
    # A unique measure is not a key.
    assert detect_primary_key(cols("amount,label\n10,a\n20,a\n"), "t") is None
    # Duplicates or blanks disqualify a column.
    assert detect_primary_key(cols("item_id,x\nA,1\nA,2\n"), "items") is None
    assert detect_primary_key(cols("item_id,x\nA,1\n,2\n"), "items") is None
