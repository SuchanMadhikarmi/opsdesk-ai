import asyncio

import pytest

from opsdesk.db import get_triage_report, save_triage_report
from opsdesk.models import Evidence, TriageReport
from opsdesk.service import approve_report


def make_report(**overrides) -> TriageReport:
    data = dict(
        ticket_id=1,
        severity="high",
        category="checkout",
        likely_cause="permission missing",
        evidence=[Evidence(source="payments-500.md", snippet="NullReference in PaymentService")],
        recommended_steps=["hotfix"],
        draft_reply="We found the cause and are fixing it.",
        confidence=0.8,
    )
    data.update(overrides)
    return TriageReport(**data)


def store(report: TriageReport) -> int:
    return save_triage_report(report.ticket_id, report.model_dump(), {"ok": True, "issues": [], "feedback": ""})


def test_reject_path_marks_rejected() -> None:
    rid = store(make_report())
    result = asyncio.run(approve_report(rid, approved=False))
    assert result["status"] == "rejected"
    assert get_triage_report(rid)["status"] == "rejected"


def test_double_decision_is_idempotent() -> None:
    rid = store(make_report())
    asyncio.run(approve_report(rid, approved=False))
    again = asyncio.run(approve_report(rid, approved=False))
    assert again["status"] == "rejected"


def test_invalid_status_rejected() -> None:
    rid = store(make_report())
    with pytest.raises(ValueError, match="Invalid status"):
        asyncio.run(approve_report(rid, approved=True, status="closed"))


def test_empty_note_rejected() -> None:
    rid = store(make_report(draft_reply="   "))
    with pytest.raises(ValueError, match="empty note"):
        asyncio.run(approve_report(rid, approved=True))


def test_missing_evidence_rejected() -> None:
    rid = store(make_report(evidence=[]))
    with pytest.raises(ValueError, match="no evidence"):
        asyncio.run(approve_report(rid, approved=True))


def test_low_confidence_rejected() -> None:
    rid = store(make_report(confidence=0.1))
    with pytest.raises(ValueError, match="confidence too low"):
        asyncio.run(approve_report(rid, approved=True))


def test_unknown_report_rejected() -> None:
    with pytest.raises(ValueError, match="not found"):
        asyncio.run(approve_report(99999, approved=True))
