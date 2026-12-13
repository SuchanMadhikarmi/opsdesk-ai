import asyncio
from contextlib import nullcontext
from pathlib import Path

import pytest

import opsdesk.service as svc
from opsdesk.models import Evidence, QAResult, TriageReport
from opsdesk.retrieval import RetrievalResult, RunbookChunk


class FakeAgent:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeRun:
    def __init__(self, output) -> None:
        self._output = output
        self.final_output = output

    def final_output_as(self, _type):
        return self._output


class DummyMCP:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _report() -> TriageReport:
    return TriageReport(
        ticket_id=999,
        severity="high",
        category="checkout",
        likely_cause="null provider config",
        evidence=[Evidence(source="payments-500.md", snippet="NullReference in PaymentService")],
        recommended_steps=["restore config"],
        draft_reply="We are fixing it.",
        confidence=0.77,
    )


def _strong() -> RetrievalResult:
    chunk = RunbookChunk(
        Path("payments-500.md"), "Runbook: Checkout 500", "Symptoms", "NullReference in PaymentService"
    )
    return RetrievalResult([chunk], "embedding", False, 0.8)


def _weak() -> RetrievalResult:
    chunk = RunbookChunk(Path("unrelated.md"), "Unrelated", "Symptoms", "Nothing useful here")
    return RetrievalResult([chunk], "embedding", True, 0.1)


@pytest.fixture
def fake_stack(monkeypatch):
    def fake_run(agent, *_args, **_kwargs):
        if agent.name == "Researcher":
            return FakeRun("Evidence: payments-500.md says NullReference in PaymentService.")
        if agent.name == "QAReviewer":
            return FakeRun(QAResult(ok=True, issues=[], feedback="looks good"))
        return FakeRun(_report())

    async def _run(*args, **kwargs):
        return fake_run(*args, **kwargs)

    async def fake_retrieve(_query, k=3):
        return _strong()

    monkeypatch.setattr(svc, "Runner", type("R", (), {"run": staticmethod(_run)}))
    monkeypatch.setattr(svc, "runbook_server", lambda: DummyMCP())
    monkeypatch.setattr(svc, "build_researcher", lambda **_: FakeAgent("Researcher"))
    monkeypatch.setattr(svc, "build_coordinator", lambda **_: FakeAgent("TriageCoordinator"))
    monkeypatch.setattr(svc, "build_qa_agent", lambda **_: FakeAgent("QAReviewer"))
    monkeypatch.setattr(svc, "make_model", lambda: None)
    monkeypatch.setattr(svc, "trace", lambda name: nullcontext())
    monkeypatch.setattr(svc, "disable_cloud_tracing", lambda: None)
    monkeypatch.setattr(svc, "install_log_tracer", lambda: None)
    monkeypatch.setattr(svc, "retrieve_runbooks", fake_retrieve)
    monkeypatch.setattr(svc, "_TRACER_READY", True, raising=False)


def test_triage_persists_grounded_report(fake_stack) -> None:
    result = asyncio.run(svc.triage_ticket(1))
    assert result["report_id"] > 0
    assert result["report"]["ticket_id"] == 1
    assert result["report"]["confidence"] == pytest.approx(0.77)
    assert result["retrieval"]["weak"] is False

    stored = svc.get_triage_report(result["report_id"])
    assert stored is not None
    assert stored["status"] == "pending"
    assert stored["report"]["evidence"][0]["source"] == "payments-500.md"


def test_weak_retrieval_clears_evidence_and_caps_confidence(fake_stack, monkeypatch) -> None:
    async def weak(_query, k=3):
        return _weak()

    monkeypatch.setattr(svc, "retrieve_runbooks", weak)
    result = asyncio.run(svc.triage_ticket(1))
    assert result["retrieval"]["weak"] is True
    assert result["report"]["evidence"] == []
    assert result["report"]["confidence"] <= svc.WEAK_EVIDENCE_CONFIDENCE


def test_triage_unknown_ticket_raises(fake_stack) -> None:
    with pytest.raises(ValueError, match="not found"):
        asyncio.run(svc.triage_ticket(999999))


def test_revise_creates_new_version(fake_stack) -> None:
    first = asyncio.run(svc.triage_ticket(1))
    old_id = first["report_id"]
    result = asyncio.run(svc.revise_report(old_id, "  Edited reply  "))
    assert result["report_id"] != old_id
    assert result["report"]["draft_reply"] == "Edited reply"
    assert result["report"]["ticket_id"] == 1
    assert svc.get_triage_report(old_id)["status"] == "superseded"
    assert svc.get_triage_report(result["report_id"])["status"] == "pending"


def test_revise_unchanged_returns_same(fake_stack) -> None:
    first = asyncio.run(svc.triage_ticket(2))
    same = asyncio.run(svc.revise_report(first["report_id"], "  We are fixing it.  "))
    assert same.get("unchanged") is True
    assert same["report_id"] == first["report_id"]


def test_revise_rejects_empty_and_non_pending(fake_stack) -> None:
    first = asyncio.run(svc.triage_ticket(3))
    rid = first["report_id"]
    with pytest.raises(ValueError, match="empty"):
        asyncio.run(svc.revise_report(rid, "   "))
    svc.decide_report(rid, "rejected", "tester")
    with pytest.raises(ValueError, match="pending"):
        asyncio.run(svc.revise_report(rid, "new reply"))
