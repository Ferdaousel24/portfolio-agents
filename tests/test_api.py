import json

from fastapi.testclient import TestClient

from portfolio_agents.api import create_app


def events(client, run_id):
    with client.stream("GET", f"/api/runs/{run_id}/events") as r:
        return [json.loads(l[6:]) for l in r.iter_lines() if l.startswith('data: {"')]


def test_report_run_streams_events_and_result():
    c = TestClient(create_app(delay=0))
    assert c.get("/api/health").json()["mock"] is True
    run_id = c.post("/api/runs", json={"mode": "report", "portfolio": "balanced.json"}).json()["id"]
    evs = events(c, run_id)
    assert evs[0]["type"] == "run_started" and evs[-1]["type"] == "done"
    assert evs[-1]["counters"]["llm_calls"] > 0
    assert c.get(f"/api/runs/{run_id}/result").json()["kind"] == "report"


def test_upload_is_validated():
    c = TestClient(create_app(delay=0))
    bad = [{"symbol": "AAPL", "sector": "Tech", "quantity": -1, "purchase_price": 1,
            "total_invested": 1, "purchase_date": "2023-01-01"}]
    r = c.post("/api/runs", json={"mode": "report", "holdings": bad})
    assert r.status_code == 422 and r.json()["problems"]


def test_path_traversal_is_refused():
    c = TestClient(create_app(delay=0))
    assert c.post("/api/runs", json={"mode": "report", "portfolio": "../x.json"}).status_code == 400
