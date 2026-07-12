"""Knowledge base API tests.

Regression coverage for the page=0 negative-offset 500 bug.
"""


def test_list_documents_page0(client, auth_headers):
    """page=0 must NOT trigger negative-offset SQL error (was 500)."""
    resp = client.get("/api/knowledge/documents", params={"page": 0, "size": 10}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert "content" in data
    assert "totalElements" in data
    assert isinstance(data["content"], list)


def test_list_documents_page1(client, auth_headers):
    resp = client.get("/api/knowledge/documents", params={"page": 1, "size": 10}, headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "totalPages" in data


def test_list_documents_requires_auth(client):
    resp = client.get("/api/knowledge/documents")
    assert resp.status_code == 401