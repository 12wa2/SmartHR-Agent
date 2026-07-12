"""Pytest fixtures for SmartHR API tests.

Uses FastAPI TestClient (in-process, no uvicorn needed).
Requires MySQL running; Chroma/Redis only for health tests.
"""
import uuid

import pymysql
import pytest
from fastapi.testclient import TestClient

from src.main import app

_DB = dict(host="localhost", user="smarthr", password="smarthr123", database="smarthr")


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def test_user(client):
    """Register a fresh HR user, yield creds+token, clean up after."""
    suffix = uuid.uuid4().hex[:8]
    email = f"pytest_{suffix}@test.com"
    company_name = f"PyTestCo_{suffix}"
    pwd = "Test123456"

    r = client.post("/api/auth/register", json={
        "email": email, "password": pwd, "name": "PyTester",
        "role": "HR", "companyName": company_name,
    })
    assert r.status_code == 200, r.text

    r = client.post("/api/auth/login", json={"email": email, "password": pwd})
    assert r.status_code == 200, r.text
    data = r.json()["data"]

    yield {
        "email": email, "password": pwd, "token": data["token"],
        "company_id": data["companyId"], "user_id": data["userId"],
    }

    conn = pymysql.connect(**_DB)
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM jobs WHERE company_id=%s", (data["companyId"],))
        cur.execute("DELETE FROM resumes WHERE company_id=%s", (data["companyId"],))
        cur.execute("DELETE FROM knowledge_documents WHERE company_id=%s", (data["companyId"],))
        cur.execute("DELETE FROM users WHERE id=%s", (data["userId"],))
        cur.execute("DELETE FROM companies WHERE id=%s", (data["companyId"],))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def auth_headers(test_user):
    return {"Authorization": f"Bearer {test_user['token']}"}