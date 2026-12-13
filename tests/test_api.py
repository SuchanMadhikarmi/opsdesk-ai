from fastapi.testclient import TestClient

from opsdesk.api import app
from opsdesk.db import save_triage_report

client = TestClient(app)


def _store_report(ticket_id: int = 1) -> int:
    report = {
        "ticket_id": ticket_id,
        "severity": "high",
        "category": "checkout",
        "likely_cause": "x",
        "evidence": [{"source": "payments-500.md", "snippet": "b"}],
        "recommended_steps": ["s"],
        "draft_reply": "hello",
        "confidence": 0.8,
        "needs_human_approval": True,
    }
    return save_triage_report(ticket_id, report, {"ok": True, "issues": [], "feedback": ""})


def test_health() -> None:
    assert client.get("/api/health").json() == {"status": "ok"}


def test_list_tickets() -> None:
    res = client.get("/api/tickets")
    assert res.status_code == 200
    assert len(res.json()) >= 3


def test_get_ticket_404() -> None:
    assert client.get("/api/tickets/99999").status_code == 404


def test_get_ticket() -> None:
    res = client.get("/api/tickets/1")
    assert res.status_code == 200
    assert res.json()["id"] == 1


def test_logs() -> None:
    assert client.get("/api/tickets/1/logs").status_code == 200


def test_get_report() -> None:
    rid = _store_report(1)
    res = client.get(f"/api/reports/{rid}")
    assert res.status_code == 200
    assert res.json()["report"]["ticket_id"] == 1


def test_latest_report_404_before_triage() -> None:
    assert client.get("/api/tickets/424242/report").status_code == 404


def test_approve_reject_by_id() -> None:
    rid = _store_report(1)
    res = client.post(f"/api/reports/{rid}/approve", json={"approved": False})
    assert res.status_code == 200
    assert res.json()["status"] == "rejected"


def test_approve_invalid_status_422() -> None:
    rid = _store_report(1)
    res = client.post(f"/api/reports/{rid}/approve", json={"approved": True, "status": "closed"})
    assert res.status_code == 422


def test_approver_key_required(monkeypatch) -> None:
    import opsdesk.api as api

    monkeypatch.setattr(api, "APPROVER_API_KEY", "secret")
    rid = _store_report(1)
    missing = client.post(f"/api/reports/{rid}/approve", json={"approved": False})
    assert missing.status_code == 401
    ok = client.post(
        f"/api/reports/{rid}/approve",
        json={"approved": False},
        headers={"X-API-Key": "secret"},
    )
    assert ok.status_code == 200


def test_request_id_header() -> None:
    res = client.get("/api/health")
    assert res.headers.get("X-Request-ID")


def test_create_ticket_and_search() -> None:
    res = client.post(
        "/api/tickets",
        json={"title": "Billing portal blank page", "body": "White screen after login", "customer": "initech"},
    )
    assert res.status_code == 201
    created = res.json()
    assert created["id"] > 0
    assert created["status"] == "open"

    found = client.get("/api/tickets", params={"q": "Billing portal"}).json()
    assert any(t["id"] == created["id"] for t in found)


def test_create_ticket_validation() -> None:
    assert client.post("/api/tickets", json={"title": "", "body": "x"}).status_code == 422


def test_filter_by_status() -> None:
    rows = client.get("/api/tickets", params={"status": "open"}).json()
    assert rows and all(t["status"] == "open" for t in rows)


def test_ticket_summary() -> None:
    summary = client.get("/api/tickets/summary").json()
    assert summary["total"] >= 3
    assert "open" in summary["counts"]


def test_report_history() -> None:
    rid = _store_report(1)
    history = client.get("/api/tickets/1/reports").json()
    assert any(r["id"] == rid for r in history)
    assert all("report_json" not in r for r in history)


def test_revise_endpoint(monkeypatch) -> None:
    import opsdesk.api as api

    async def fake_revise(report_id, draft_reply, revised_by="human"):
        return {"report_id": report_id + 1, "report": {"draft_reply": draft_reply}, "qa": {"ok": True}}

    monkeypatch.setattr(api, "revise_report", fake_revise)
    rid = _store_report(1)
    res = client.post(f"/api/reports/{rid}/revise", json={"draft_reply": "edited reply"})
    assert res.status_code == 200
    assert res.json()["report"]["draft_reply"] == "edited reply"


def test_revise_endpoint_validation() -> None:
    rid = _store_report(1)
    assert client.post(f"/api/reports/{rid}/revise", json={"draft_reply": ""}).status_code == 422


def test_triage_stream_contract(monkeypatch) -> None:
    import opsdesk.api as api

    async def fake_triage(ticket_id, on_event=None):
        await on_event({"stage": "retrieval", "progress": 15, "message": "selected"})
        return {"report_id": 1, "report": {"ticket_id": ticket_id}, "qa": {"ok": True}}

    monkeypatch.setattr(api, "triage_ticket", fake_triage)
    with client.stream("POST", "/api/tickets/1/triage/stream") as res:
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")
        body = "".join(res.iter_text())
    assert '"stage": "retrieval"' in body
    assert '"stage": "complete"' in body
