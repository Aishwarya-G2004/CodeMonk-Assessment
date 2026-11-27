"""Chat end to end (scripted LLM, fake embedder): routing, memory, isolation, persistence, API, SSE."""

import json

import pytest
from fastapi.testclient import TestClient

from app.core.errors import UpstreamServiceError
from app.orchestration.chat_service import ChatService
from tests.fakes import FakeEmbedder, ScriptedLLM

pytestmark = pytest.mark.db

STORES = b"store_id,store_name,store_manager\nS1,Alpha,Asha\nS2,Beta,Bala\n"
ORDERS = b"order_id,store_id,amount\nO1,S1,100\nO2,S1,50\nO3,S2,40\n"
POLICY = b"""RETURN POLICY
Document Date: 2025-01-01

Return Window
-------------
Items may be returned within 15 days.
"""


@pytest.fixture()
def loaded(db_session, ingestion):
    for name, data in [("stores.csv", STORES), ("orders.csv", ORDERS), ("policy.txt", POLICY)]:
        assert ingestion.ingest(name, data).file.status == "ready"
    return db_session


def _route(route, q, **kw):
    return {"standalone_question": q, "route": route, "reason": "test", **kw}


def _sql_plan(sql):
    return {
        "answerable": True,
        "sql": sql,
        "tables": [],
        "explanation": "e",
        "assumptions": [],
        "reason": None,
    }


TOP_STORE_SQL = (
    "SELECT s.store_name, s.store_manager, sum(o.amount) AS revenue FROM orders o JOIN stores s "
    "ON s.store_id = o.store_id GROUP BY 1, 2 ORDER BY 3 DESC"
)


def test_sql_question_then_follow_up_uses_memory(loaded):
    llm = ScriptedLLM(
        _route("sql", "Which store has the highest revenue?"),
        _sql_plan(TOP_STORE_SQL),
        {"answer": "Alpha had the highest revenue, 150, managed by Asha [T1]."},
        _route("sql", "What was Beta's revenue?"),  # router resolves "the second one" from memory
        _sql_plan("SELECT sum(amount) AS revenue FROM orders WHERE store_id = 'S2'"),
        {"answer": "Beta's revenue was 40 [T1]."},
    )
    chats = ChatService(loaded, llm=llm, embedder=FakeEmbedder())
    chat = chats.create_chat()
    first = chats.send_message(chat.id, "Which store has the highest revenue?")
    assert first.status == "complete" and first.route == "sql"
    (cit,) = first.citations
    assert cit["type"] == "table" and cit["tables"] == ["orders", "stores"]
    assert "uploaded_data.orders" in cit["sql"] and cit["rows"][0] == ["Alpha", "Asha", "150"]
    assert first.extra["memory_note"].startswith("store_name=Alpha, store_manager=Asha, revenue=150")

    second = chats.send_message(chat.id, "And the second one?")
    router_prompt = llm.prompts[3][1]["content"]
    assert "User: Which store has the highest revenue?" in router_prompt
    assert "store_name=Alpha" in router_prompt and "NEW MESSAGE: And the second one?" in router_prompt
    assert second.extra["standalone_question"] == "What was Beta's revenue?"
    assert "40" in second.content

    stored = chats.get_chat(chat.id)
    assert [m.role for m in stored.messages] == ["user", "assistant", "user", "assistant"]
    assert stored.title == "Which store has the highest revenue?"


def test_chats_do_not_share_context(loaded):
    llm = ScriptedLLM(_route("conversation", "Note the codeword"), _route("conversation", "Summarize"))
    chats = ChatService(loaded, llm=llm, embedder=FakeEmbedder())
    a, b = chats.create_chat(), chats.create_chat()
    chats.send_message(a.id, "Please note the codeword PINEAPPLE")
    reply_b = chats.send_message(b.id, "Summarize what we discussed")
    # Chat B sees only its own history: chat A's message never reaches its prompts.
    assert "PINEAPPLE" in json.dumps(llm.prompts[0])
    assert "PINEAPPLE" not in json.dumps(llm.prompts[1])
    assert reply_b.content == "We haven't discussed anything yet in this chat."


def test_document_question_cites_file_date_section(loaded):
    llm = ScriptedLLM(
        _route("documents", "What is the return window?"),
        {"found": True, "answer": "Returns are accepted within 15 days [E2]."},
    )
    chats = ChatService(loaded, llm=llm, embedder=FakeEmbedder())
    msg = chats.send_message(chats.create_chat().id, "What is the return window?")
    (cit,) = msg.citations
    assert (cit["type"], cit["filename"], cit["document_date"], cit["section"]) == (
        "document",
        "policy.txt",
        "2025-01-01",
        "Return Window",
    )


def test_hybrid_combines_table_and_document_evidence(loaded):
    llm = ScriptedLLM(
        _route(
            "hybrid",
            "Was order O1 returnable after 20 days?",
            sql_question="Order O1 details",
            doc_question="What is the return window?",
        ),
        _sql_plan("SELECT order_id, amount FROM orders WHERE order_id = 'O1'"),
        {"answer": "Order O1 (amount 100) [T1] is outside the 15-day window [E2], so no."},
    )
    chats = ChatService(loaded, llm=llm, embedder=FakeEmbedder())
    msg = chats.send_message(chats.create_chat().id, "Was order O1 returnable after 20 days?")
    assert msg.route == "hybrid" and [c["id"] for c in msg.citations] == ["T1", "E2"]


def test_web_off_never_calls_web_search(loaded, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("web search must not run when the toggle is off")

    monkeypatch.setattr("app.orchestration.graph.search_web", forbidden)
    llm = ScriptedLLM(
        _route("web", "What is Amazon India's return window?", web_query="amazon returns"),
        {"found": False, "answer": "The uploaded documents do not cover Amazon India."},
    )
    chats = ChatService(loaded, llm=llm, embedder=FakeEmbedder())
    msg = chats.send_message(
        chats.create_chat().id, "What is Amazon India's return window?", web_search=False
    )
    assert msg.route == "documents" and msg.extra["outcome"] == "not_found" and msg.citations == []
    assert "Web search is off" in msg.content and msg.web_search_enabled is False


def test_web_on_cites_title_and_url(loaded, monkeypatch):
    from app.services.citations.builder import WebResult

    monkeypatch.setattr("app.orchestration.graph.web_search_available", lambda s: True)
    monkeypatch.setattr(
        "app.orchestration.graph.search_web",
        lambda q, s: [WebResult("Shop returns", "https://shop.example/returns", "10 days")],
    )
    llm = ScriptedLLM(
        _route("web", "Shop return window?", web_query="shop return window"),
        {"answer": "The shop allows 10 days [W1]."},
    )
    chats = ChatService(loaded, llm=llm, embedder=FakeEmbedder())
    msg = chats.send_message(chats.create_chat().id, "Shop return window?", web_search=True)
    assert msg.citations == [
        {
            "id": "W1",
            "type": "web",
            "title": "Shop returns",
            "url": "https://shop.example/returns",
            "snippet": "10 days",
        }
    ]
    assert msg.web_search_enabled is True


def test_llm_outage_is_stored_as_readable_error(loaded):
    class DownLLM:
        def complete_json(self, *a, **k):
            raise UpstreamServiceError("The language model service is unavailable right now.")

    chats = ChatService(loaded, llm=DownLLM(), embedder=FakeEmbedder())
    chat = chats.create_chat()
    msg = chats.send_message(chat.id, "Are opened items returnable?")  # router falls back, docs LLM fails
    assert msg.status == "error" and "unavailable" in msg.content
    assert [m.role for m in chats.get_chat(chat.id).messages] == ["user", "assistant"]


@pytest.fixture()
def api(loaded, monkeypatch):
    from app.main import create_app

    llm = ScriptedLLM(
        _route("sql", "Total amount?"),
        _sql_plan("SELECT sum(amount) AS total FROM orders"),
        {"answer": "The total is 190 [T1]."},
    )
    monkeypatch.setattr("app.orchestration.chat_service.LLMClient", lambda settings: llm)
    monkeypatch.setattr("app.services.rag.answerer.get_embedding_service", FakeEmbedder)
    return TestClient(create_app())


def test_chat_api_lifecycle_and_persistence(api, loaded, test_database_url):
    chat = api.post("/chats", json={}).json()
    msg = api.post(f"/chats/{chat['id']}/messages", json={"content": "Total amount?"}).json()
    assert msg["role"] == "assistant" and msg["citations"][0]["id"] == "T1" and msg["route"] == "sql"

    # "Restart": brand-new app instance and connection pool; history must come back from Postgres.
    from app.main import create_app
    from tests.conftest import _clear_caches

    loaded.close()  # a real restart drops every connection; do the same before discarding the pool
    _clear_caches()
    fresh = TestClient(create_app())
    detail = fresh.get(f"/chats/{chat['id']}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1]["content"] == "The total is 190 [T1]."
    listed = fresh.get("/chats").json()
    assert listed[0]["id"] == chat["id"] and listed[0]["message_count"] == 2

    assert fresh.patch(f"/chats/{chat['id']}", json={"title": "Totals"}).json()["title"] == "Totals"
    assert fresh.delete(f"/chats/{chat['id']}").status_code == 204
    assert fresh.get(f"/chats/{chat['id']}").status_code == 404


def test_streaming_endpoint_sends_stages_then_message(api):
    chat = api.post("/chats", json={}).json()
    with api.stream("POST", f"/chats/{chat['id']}/messages/stream", json={"content": "Total amount?"}) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    events = [block.split("\n")[0].removeprefix("event: ") for block in body.strip().split("\n\n")]
    assert events[0] == "stage" and events[-1] == "message" and "stage" in events[1:-1]
    final = json.loads(body.strip().split("\n\n")[-1].split("data: ", 1)[1])
    assert final["content"] == "The total is 190 [T1]."
