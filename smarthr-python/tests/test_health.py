"""Health check tests."""


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "UP"


def test_db_status(client):
    resp = client.get("/api/health/db-status")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["mysql"] is True
    assert data["redis"] is True