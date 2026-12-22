"""Tests run against a real PostgreSQL (via pgserver, a test-harness-only
dependency) so unique constraints and SELECT ... FOR UPDATE behave exactly
as in production. The application itself requires PostgreSQL; no SQLite
or in-memory storage is used anywhere."""

import os
import tempfile

import pgserver
import pytest

_pg = pgserver.get_server(tempfile.mkdtemp(prefix="prowider-test-pg-"))
os.environ["DATABASE_URL"] = _pg.get_uri()
os.environ["WEBHOOK_SECRET"] = "test-webhook-secret"
os.environ["TEST_TOOLS_TOKEN"] = "test-token"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    init_db()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def session(client):
    with SessionLocal() as db_session:
        yield db_session


def service_id(client, name: str) -> int:
    return next(s["id"] for s in client.get("/api/services").json() if s["name"] == name)


def submit(client, service: str, mobile: str, description: str = "Need this service urgently"):
    return client.post(
        "/api/leads",
        json={
            "customer_name": "Test Customer",
            "mobile_number": mobile,
            "city": "Mumbai",
            "service_id": service_id(client, service),
            "description": description,
        },
    )
