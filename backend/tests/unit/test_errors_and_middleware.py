"""Error envelope and request-ID behaviour, exercised against a throwaway app
so the tests do not depend on real endpoints or the database."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import NotFoundError, register_error_handlers
from app.core.middleware import REQUEST_ID_HEADER, RequestContextMiddleware


class Payload(BaseModel):
    amount: int


def build_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)

    @app.get("/missing")
    def missing() -> None:
        raise NotFoundError("Invoice not found")

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("password=hunter2 connection to 10.0.0.5 failed")

    @app.post("/validate")
    def validate(payload: Payload) -> Payload:
        return payload

    return app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(build_app(), raise_server_exceptions=False) as c:
        yield c


def test_app_error_uses_envelope_with_request_id(client: TestClient) -> None:
    response = client.get("/missing")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["message"] == "Invoice not found"
    assert error["request_id"] == response.headers[REQUEST_ID_HEADER]


def test_unhandled_error_does_not_leak_internals(client: TestClient) -> None:
    response = client.get("/boom")
    assert response.status_code == 500
    body = response.text
    assert "hunter2" not in body
    assert "10.0.0.5" not in body
    assert "Traceback" not in body
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    # The request ID must survive an unhandled error so support can find the log line.
    assert error["request_id"]
    assert error["request_id"] == response.headers.get(REQUEST_ID_HEADER)


def test_validation_error_does_not_echo_input(client: TestClient) -> None:
    response = client.post("/validate", json={"amount": "SECRET-VALUE-123"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["loc"] == ["body", "amount"]
    assert "SECRET-VALUE-123" not in response.text


def test_unknown_route_uses_envelope(client: TestClient) -> None:
    response = client.get("/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_request_id_generated_when_absent(client: TestClient) -> None:
    first = client.get("/missing").headers[REQUEST_ID_HEADER]
    second = client.get("/missing").headers[REQUEST_ID_HEADER]
    assert first and second and first != second


def test_valid_incoming_request_id_is_propagated(client: TestClient) -> None:
    response = client.get("/missing", headers={REQUEST_ID_HEADER: "abc-123_DEF.456"})
    assert response.headers[REQUEST_ID_HEADER] == "abc-123_DEF.456"
    assert response.json()["error"]["request_id"] == "abc-123_DEF.456"


@pytest.mark.parametrize("bad", ["short", "has spaces in it", "x" * 65, "inject\\nline"])
def test_unsafe_incoming_request_id_is_replaced(client: TestClient, bad: str) -> None:
    response = client.get("/missing", headers={REQUEST_ID_HEADER: bad})
    assert response.headers[REQUEST_ID_HEADER] != bad
