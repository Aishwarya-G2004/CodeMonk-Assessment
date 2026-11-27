"""Chart specs are built from SQL rows only."""

from decimal import Decimal
from types import SimpleNamespace

from app.services.charts.spec import build_chart, chart_title, humanize


def _ans(columns, rows):
    return SimpleNamespace(columns=columns, rows=rows)


def test_bar_chart_uses_readable_labels_and_exact_values():
    ans = _ans(
        ["store_id", "store_name", "revenue_inr"],
        [["S04", "Connaught Place", Decimal("5839148.75")], ["S06", "Hitech City", Decimal("4901100.90")]],
    )
    spec = build_chart("bar", "Show a bar chart of revenue by store for 2025", ans)
    assert spec["x_key"] == "store_name" and spec["series"] == [
        {"key": "revenue_inr", "label": "Revenue (INR)"}
    ]
    assert spec["data"] == [
        {"store_name": "Connaught Place", "revenue_inr": 5839148.75},
        {"store_name": "Hitech City", "revenue_inr": 4901100.9},
    ]
    assert spec["title"] == "Revenue by store for 2025" and spec["citation_id"] == "T1"


def test_top_n_trims_extra_tie_rows():
    rows = [[f"S{i}", Decimal(100 - i)] for i in range(7)]
    spec = build_chart(
        "bar", "Show the result as a bar chart of the top 5 stores", _ans(["store", "revenue"], rows)
    )
    assert len(spec["data"]) == 5


def test_line_and_pie():
    rows = [["2025-01", 16], ["2025-02", 23]]
    line = build_chart("line", "line chart of units per month", _ans(["month", "units_sold"], rows))
    assert line["type"] == "line" and [d["units_sold"] for d in line["data"]] == [16.0, 23.0]
    pie = build_chart("pie", "pie chart", _ans(["category", "revenue", "orders"], [["A", 1, 2], ["B", 3, 4]]))
    assert len(pie["series"]) == 1


def test_no_numeric_column_means_no_chart():
    assert build_chart("bar", "chart", _ans(["name"], [["a"], ["b"]])) is None
    assert build_chart("bar", "chart", _ans(["a", "b"], [])) is None


def test_labels():
    assert humanize("total_refund_inr") == "Total refund (INR)"
    assert chart_title("Please show me a pie chart of sales by region?") == "Sales by region"
