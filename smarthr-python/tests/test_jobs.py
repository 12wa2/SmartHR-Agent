"""Jobs API tests."""


def test_create_job(client, auth_headers):
    resp = client.post("/api/jobs", json={
        "title": "PyTest Engineer", "description": "build tests",
        "requirements": "pytest", "department": "QA",
        "skills": '["Python","pytest"]', "experienceYears": 3,
        "educationLevel": "Bachelor",
    }, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    job = resp.json()["data"]
    assert job["title"] == "PyTest Engineer"
    assert job["department"] == "QA"
    assert job["id"]


def test_list_jobs(client, auth_headers):
    client.post("/api/jobs", json={"title": "List Test Job"}, headers=auth_headers)
    resp = client.get("/api/jobs", headers=auth_headers)
    assert resp.status_code == 200
    jobs = resp.json()["data"]
    assert any(j["title"] == "List Test Job" for j in jobs)


def test_create_job_requires_auth(client):
    resp = client.post("/api/jobs", json={"title": "no auth"})
    assert resp.status_code == 401


def test_update_job(client, auth_headers):
    create = client.post("/api/jobs", json={"title": "To Update"}, headers=auth_headers)
    job_id = create.json()["data"]["id"]
    resp = client.put("/api/jobs/" + str(job_id), json={
        "title": "Updated Title", "status": "CLOSED",
    }, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["title"] == "Updated Title"