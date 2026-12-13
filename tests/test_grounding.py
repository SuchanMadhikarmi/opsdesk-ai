from pathlib import Path

from opsdesk.models import Evidence, TriageReport
from opsdesk.retrieval import RunbookChunk
from opsdesk.service import _ground_report


def make(evidence: list[Evidence]) -> TriageReport:
    return TriageReport(
        ticket_id=1,
        severity="high",
        category="x",
        likely_cause="y",
        evidence=evidence,
        recommended_steps=["s"],
        draft_reply="r",
        confidence=0.7,
    )


DOCS = [
    RunbookChunk(
        Path("/tmp/payments-500.md"),
        "Runbook: Checkout 500",
        "Symptoms",
        "HTTP 500 on checkout with NullReference in PaymentService.",
    )
]


def test_grounding_keeps_valid_citation() -> None:
    report = make([Evidence(source="payments-500.md", snippet="HTTP 500 on checkout")])
    out = _ground_report(report, DOCS)
    assert out.evidence[0].source == "payments-500.md"


def test_grounding_replaces_invented_source_with_fallback() -> None:
    report = make([Evidence(source="made-up.md", snippet="nonsense")])
    out = _ground_report(report, DOCS)
    assert out.evidence[0].source == "payments-500.md"
    assert "HTTP 500" in out.evidence[0].snippet


def test_grounding_with_no_docs_clears_evidence() -> None:
    report = make([Evidence(source="made-up.md", snippet="nonsense")])
    out = _ground_report(report, [])
    assert out.evidence == []
