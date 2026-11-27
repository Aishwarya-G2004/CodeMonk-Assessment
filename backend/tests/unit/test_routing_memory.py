"""Router guards/fallback, memory transcript, citation values, composer number checks, web client."""

from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import UpstreamServiceError
from app.services.citations.builder import json_value
from app.services.hybrid.composer import ungrounded
from app.services.memory.conversation import Turn, result_memory_note, transcript
from app.services.routing.router import RouteDecision, apply_guards, heuristic_route
from app.services.web_search.tavily import search_web, web_search_available


def _guard(route, web=False, tables=True, docs=True, **kw):
    d = RouteDecision(standalone_question=kw.pop("q", "question"), route=route, **kw)
    return apply_guards(
        d, question=d.standalone_question, web_enabled=web, has_tables=tables, has_documents=docs
    )


def test_web_route_impossible_when_web_is_off():
    d = _guard("web", web=False, web_query="amazon returns")
    assert d.route == "documents" and d.doc_question == "question"
    assert _guard("web", web=True).route == "web"


def test_routes_fall_back_to_what_is_uploaded():
    assert _guard("hybrid", docs=False).route == "sql"
    assert _guard("hybrid", tables=False).route == "documents"
    assert _guard("sql", tables=False).route == "documents"
    h = _guard("hybrid")
    assert h.sql_question == "question" and h.doc_question == "question"  # sub-questions filled in


def test_chart_request_detected_even_if_router_missed_it():
    assert _guard("sql", q="Show a bar chart of revenue by category").chart == "bar"
    assert _guard("sql", q="Plot a line graph of units per month").chart == "line"


@pytest.mark.parametrize(
    ("question", "route"),
    [
        ("Summarize what we discussed so far.", "conversation"),
        ("What is the total refund amount by region?", "sql"),
        ("Are opened earbuds returnable?", "documents"),
    ],
)
def test_heuristic_fallback(question, route):
    d = heuristic_route(question, has_tables=True, has_documents=True)
    assert d.route == route and d.fallback


def test_transcript_includes_data_notes_and_clips():
    turns = [
        Turn("user", "Which store had the highest revenue?"),
        Turn(
            "assistant",
            "VoltKart Connaught Place [T1].",
            "store_name=VoltKart Connaught Place, revenue=5839148.75",
        ),
        Turn("user", "x" * 1000),
    ]
    text = transcript(turns)
    assert "Assistant: VoltKart Connaught Place [T1]." in text
    assert "data behind that answer: store_name=VoltKart Connaught Place" in text
    assert len(text.splitlines()[-1]) < 420


def test_result_memory_note():
    note = result_memory_note(["store", "rev"], [["A", 1], ["B", 2], ["C", 3]], max_rows=2)
    assert note == "store=A, rev=1; store=B, rev=2 (+1 more rows)"


def test_json_values_are_exact():
    assert json_value(Decimal("5839148.75000000")) == "5839148.75"
    assert json_value(Decimal("100")) == "100"
    assert json_value(Decimal("0.00")) == "0"


def _sql(rows, columns=("store", "revenue")):
    return SimpleNamespace(
        rows=rows, columns=list(columns), row_count=len(rows), explanation="", assumptions=[], rules=[]
    )


def test_composer_numbers_checked_against_sql_rows():
    sql = [_sql([["Connaught Place", Decimal("5839148.75")], ["Hitech City", Decimal("4901100.90")]])]
    ok = "Connaught Place led with INR 5,839,148.75, ahead of Hitech City (4901100.9) [T1]."
    assert ungrounded(ok, question="q", sql=sql, docs=[], web=[]) == set()
    assert ungrounded("Indian format 58,39,148.75 [T1]", question="q", sql=sql, docs=[], web=[]) == set()
    # Rounded/converted figures are not in the data, so they are flagged.
    assert ungrounded("About 58.4 lakh [T1]", question="q", sql=sql, docs=[], web=[]) == {"58.4"}
    assert ungrounded("Top 2 stores [T1]", question="q", sql=sql, docs=[], web=[]) == set()  # row counts ok


def test_web_search_requires_configuration_and_parses_results():
    off = Settings(_env_file=None, web_search_provider="none")
    assert not web_search_available(off)
    with pytest.raises(UpstreamServiceError, match="not configured"):
        search_web("q", off)

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["Authorization"]
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Returns policy",
                        "url": "https://example.com/returns",
                        "content": "7 days for phones",
                    },
                    {"title": "no url"},
                ]
            },
        )

    on = Settings(_env_file=None, web_search_provider="tavily", tavily_api_key="tvly-test")
    results = search_web("phone returns", on, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert [(r.title, r.url) for r in results] == [("Returns policy", "https://example.com/returns")]
    assert seen["auth"] == "Bearer tvly-test"

    failing = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(UpstreamServiceError, match="Web search failed"):
        search_web("q", on, client=failing)
