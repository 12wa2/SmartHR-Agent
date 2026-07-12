"""Auth API tests."""


def test_register_and_login(client, test_user):
    assert test_user["token"]
    assert test_user["company_id"]
    assert test_user["user_id"]


def test_get_me(client, auth_headers):
    resp = client.get("/api/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["email"].startswith("pytest_")
    assert data["role"] == "HR"
    assert data["companyId"]


def test_duplicate_register_fails(client, test_user):
    resp = client.post("/api/auth/register", json={
        "email": test_user["email"], "password": "Test123456",
        "name": "dup", "role": "HR", "companyName": "dup_co",
    })
    assert resp.status_code == 400


def test_login_wrong_password(client, test_user):
    resp = client.post("/api/auth/login", json={
        "email": test_user["email"], "password": "wrong",
    })
    assert resp.status_code == 401