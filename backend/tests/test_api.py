from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_and_meta():
    assert client.get("/api/health").json()["ok"] is True
    meta = client.get("/api/meta").json()
    assert {"residential", "commercial", "land"} <= set(meta["property_types"])
    assert "Χαλάνδρι" in meta["default_areas"]


def test_settings_never_return_the_password():
    saved = client.put("/api/settings", json={"crm_username": "tester", "crm_password": "secret"}).json()
    assert saved["crm_password"] == "" and saved["crm_password_set"] is True
    # an empty password from the UI keeps the stored one
    again = client.put("/api/settings", json={"crm_password": ""}).json()
    assert again["crm_password_set"] is True
    assert client.get("/api/settings").json()["crm_username"] == "tester"


def test_unknown_job_is_404():
    assert client.get("/api/jobs/nope").status_code == 404


def test_search_requires_an_area():
    res = client.post("/api/jobs", json={"areas": [], "sources": ["xe"]})
    job = res.json()
    # The job starts and fails fast with a friendly error.
    import time

    for _ in range(50):
        snap = client.get(f"/api/jobs/{job['id']}").json()
        if snap["state"] != "running":
            break
        time.sleep(0.1)
    assert snap["state"] == "error"
    assert snap["error"]["code"] == "NO_AREA"


def test_ledger_starts_empty():
    assert client.get("/api/ledger").json() == []


def test_manual_links_preview():
    res = client.post("/api/manual/links", json={
        "text": "https://www.spitogatos.gr/aggelia/1119781355\nhttps://www.example.com/x",
    }).json()
    assert res["links"] == [{"source": "spitogatos", "id": "19781355", "url": "https://www.spitogatos.gr/aggelia/1119781355"}]
    assert res["rejected"] == ["https://www.example.com/x"]


def test_manual_upload_without_links_is_refused():
    res = client.post("/api/manual", json={"text": "hello"})
    assert res.status_code == 400 and res.json()["error"]["code"] == "NO_LINKS"
