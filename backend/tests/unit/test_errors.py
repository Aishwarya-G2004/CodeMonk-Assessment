"""Error responses have one JSON shape and never leak internals."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import NotFoundError, register_exception_handlers


def _app() -> TestClient:
    app = FastAPI()
    register_exception_handlers(app)

    class Body(BaseModel):
        n: int

    @app.get("/missing")
    def missing():
        raise NotFoundError("Chat not found.", details={"chat_id": "abc"})

    @app.get("/boom")
    def boom():
        raise RuntimeError("password=hunter2 in a stack trace")

    @app.post("/validate")
    def validate(body: Body):
        return body

    return TestClient(app, raise_server_exceptions=False)


def test_app_error_shape():
    r = _app().get("/missing")
    assert r.status_code == 404
    assert r.json() == {
        "error": {"code": "not_found", "message": "Chat not found.", "details": {"chat_id": "abc"}}
    }


def test_unhandled_error_is_generic():
    r = _app().get("/boom")
    assert r.status_code == 500
    body = r.json()["error"]
    assert body["code"] == "internal_error"
    assert "hunter2" not in r.text
    assert body["details"]["request_id"]


def test_validation_error_shape():
    r = _app().post("/validate", json={"n": "not-a-number"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    assert r.json()["error"]["details"]["errors"][0]["loc"] == ["body", "n"]
