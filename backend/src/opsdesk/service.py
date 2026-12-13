import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack

from agents import Runner, trace

from .agents import build_coordinator, build_qa_agent, build_researcher, runbook_server, ticket_server
from .config import MIN_APPROVE_CONFIDENCE, WEAK_EVIDENCE_CONFIDENCE
from .db import (
    decide_report,
    get_ticket,
    get_triage_report,
    save_triage_report,
    seed_db,
    supersede_report,
    write_log,
)
from .llm import disable_cloud_tracing, make_model
from .models import Evidence, QAResult, TriageReport
from .retrieval import RunbookChunk, format_excerpts, retrieve_runbooks
from .tracing import install_log_tracer

ProgressEvent = dict
OnEvent = Callable[[ProgressEvent], Awaitable[None]] | None

_TRACER_READY = False
ALLOWED_STATUSES = {"open", "in_progress", "resolved"}
MAX_REPLY_CHARS = 4000


async def _emit(on_event: OnEvent, stage: str, progress: int, message: str, **data) -> None:
    if on_event is None:
        return
    await on_event({"stage": stage, "progress": progress, "message": message, **data})


def _ensure_tracer() -> None:
    global _TRACER_READY
    if not _TRACER_READY:
        install_log_tracer()
        _TRACER_READY = True


def _first_snippet(text: str, limit: int = 180) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and len(stripped) > 15:
            return stripped[:limit]
    return text.strip()[:limit]


def _ground_report(report: TriageReport, docs: list[RunbookChunk]) -> TriageReport:
    """Keep only evidence that cites an actually-retrieved runbook section, normalize names.

    If the model cites nothing usable, fall back to the retrieved runbooks so the
    final report always has grounded citations (never invented sources).
    """
    names = [chunk.path.name for chunk in docs]
    if not names:
        report.evidence = []
        return report

    grounded: list[Evidence] = []
    for ev in report.evidence:
        src = ev.source.replace("FILE:", "").strip()
        match = next((n for n in names if n in src or n in ev.snippet), None)
        if match:
            grounded.append(Evidence(source=match, snippet=ev.snippet.strip()))

    if grounded:
        report.evidence = grounded
    else:
        report.evidence = [
            Evidence(source=chunk.path.name, snippet=_first_snippet(chunk.text)) for chunk in docs[:2]
        ]
    return report


def _clean_qa(qa: QAResult) -> QAResult:
    qa.issues = [issue.strip() for issue in qa.issues if issue and issue.strip()]
    qa.feedback = (qa.feedback or "").strip()
    return qa


async def triage_ticket(ticket_id: int, on_event: OnEvent = None) -> dict:
    """Run the full multi-agent triage flow for one ticket.

    Orchestration is deterministic (code decides the order):
      1) retrieve relevant runbooks (code), then Researcher synthesizes evidence.
      2) Coordinator turns ticket + evidence into a structured TriageReport.
      3) QA agent reviews it; one revision pass if it fails.
      4) Report is persisted server-side and returned with a report_id.

    `on_event` receives progress events (used by the streaming endpoint).
    """
    disable_cloud_tracing()
    seed_db()
    _ensure_tracer()
    ticket = get_ticket(ticket_id)
    if not ticket:
        raise ValueError(f"Ticket {ticket_id} not found")

    model = make_model()
    write_log(ticket_id, "system", "triage_start", f"Starting triage for ticket {ticket_id}")

    ticket_text = (
        f"Ticket #{ticket['id']}\n"
        f"Title: {ticket['title']}\n"
        f"Customer: {ticket['customer']}\n"
        f"Status: {ticket['status']}\n"
        f"Body:\n{ticket['body']}\n"
    )

    async with AsyncExitStack() as stack:
        r_mcp = await stack.enter_async_context(runbook_server())
        researcher = build_researcher(model=model, mcp_servers=[r_mcp])
        coordinator = build_coordinator(model=model)
        qa_agent = build_qa_agent(model=model)

        retrieval = await retrieve_runbooks(f"{ticket['title']}\n{ticket['body']}", k=3)
        weak = retrieval.weak
        docs = [] if weak else retrieval.chunks
        excerpts = format_excerpts(docs)
        runbook_names = sorted({chunk.path.name for chunk in retrieval.chunks})
        write_log(
            ticket_id,
            "system",
            "retrieval",
            f"method={retrieval.method} weak={weak} best={retrieval.best_score:.3f} runbooks={runbook_names}",
        )
        await _emit(
            on_event,
            "retrieval",
            15,
            "No relevant runbooks found" if weak else f"Selected {len(docs)} relevant runbook section(s)",
            runbooks=runbook_names,
            method=retrieval.method,
            weak=weak,
            best_score=round(retrieval.best_score, 4),
        )

        weak_note = (
            "\n\nIMPORTANT: No relevant runbooks were retrieved. Set evidence to []. "
            "Set confidence <= 0.3 and state in likely_cause that the cause is unknown pending "
            "human investigation."
            if weak
            else ""
        )

        with trace(f"triage-ticket-{ticket_id}"):
            if weak:
                research = (
                    "No relevant runbook sections were retrieved. No grounded evidence is "
                    "available; a human must investigate."
                )
                await _emit(on_event, "research_done", 45, "No runbook evidence available")
            else:
                await _emit(on_event, "research", 30, "Researcher gathering evidence")
                research_run = await Runner.run(
                    researcher,
                    "Research this support ticket using ONLY the runbook excerpts below.\n"
                    "Cite the FILE name for each fact and quote a short snippet.\n\n"
                    f"{ticket_text}\n\nRUNBOOK EXCERPTS:\n{excerpts}",
                    max_turns=4,
                )
                research = str(research_run.final_output)
                write_log(ticket_id, "researcher", "research", research[:1000])
                await _emit(on_event, "research_done", 45, "Evidence gathered")

            await _emit(on_event, "draft", 55, "Coordinator drafting report")
            triage_result = await Runner.run(
                coordinator,
                f"{ticket_text}\n\nRUNBOOK EXCERPTS:\n{excerpts}\n\nRESEARCH FINDINGS:\n{research}\n\n"
                f"Produce the TriageReport. Cite the runbook FILE names in evidence.{weak_note}",
                max_turns=5,
            )
            report: TriageReport = triage_result.final_output_as(TriageReport)
            report.ticket_id = ticket_id
            report = _ground_report(report, docs)
            if weak:
                report.confidence = min(report.confidence, WEAK_EVIDENCE_CONFIDENCE)
            await _emit(on_event, "draft_done", 70, "Draft report ready")

            await _emit(on_event, "qa", 80, "QA reviewer validating report")
            qa_run = await Runner.run(
                qa_agent,
                f"Review this triage report and return QAResult:\n{report.model_dump_json()}",
                max_turns=5,
            )
            qa: QAResult = _clean_qa(qa_run.final_output_as(QAResult))

            if not qa.ok:
                write_log(ticket_id, "qa", "retry", qa.feedback)
                await _emit(on_event, "revision", 88, "Revising after QA feedback")
                retry = await Runner.run(
                    coordinator,
                    f"{ticket_text}\n\nRUNBOOK EXCERPTS:\n{excerpts}\n\nRESEARCH FINDINGS:\n{research}\n\n"
                    "Revise the triage report using this QA feedback. Return only the revised TriageReport.\n"
                    f"FEEDBACK:\n{qa.feedback}\n\nREPORT:\n{report.model_dump_json()}{weak_note}",
                    max_turns=5,
                )
                report = retry.final_output_as(TriageReport)
                report.ticket_id = ticket_id
                report = _ground_report(report, docs)
                if weak:
                    report.confidence = min(report.confidence, WEAK_EVIDENCE_CONFIDENCE)
                qa_run = await Runner.run(
                    qa_agent,
                    f"Review this triage report and return QAResult:\n{report.model_dump_json()}",
                    max_turns=5,
                )
                qa = _clean_qa(qa_run.final_output_as(QAResult))

            await _emit(on_event, "qa_done", 92, "QA review complete", ok=qa.ok)

    report_id = save_triage_report(ticket_id, report.model_dump(), qa.model_dump())
    write_log(ticket_id, "system", "triage_done", f"report_id={report_id} severity={report.severity} ok={qa.ok}")
    await _emit(on_event, "saved", 98, "Report saved", report_id=report_id)
    return {
        "ticket": ticket,
        "report_id": report_id,
        "report": report.model_dump(),
        "qa": qa.model_dump(),
        "retrieval": {
            "method": retrieval.method,
            "weak": weak,
            "best_score": round(retrieval.best_score, 4),
            "runbooks": runbook_names,
        },
    }


async def approve_report(
    report_id: int,
    approved: bool,
    status: str = "in_progress",
    decided_by: str = "human",
) -> dict:
    """Apply a human decision to a *server-stored* report (never trust the client payload)."""
    stored = get_triage_report(report_id)
    if not stored:
        raise ValueError(f"Report {report_id} not found")

    ticket_id = stored["ticket_id"]
    report = TriageReport(**stored["report"])
    if stored["status"] != "pending":
        return {"status": stored["status"], "report_id": report_id, "ticket_id": ticket_id, "message": "already decided"}

    write_log(ticket_id, decided_by, "approval", f"report_id={report_id} approved={approved} status={status}")

    if not approved:
        decide_report(report_id, "rejected", decided_by)
        return {"status": "rejected", "report_id": report_id, "ticket_id": ticket_id}

    if status not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid status {status!r}; allowed: {sorted(ALLOWED_STATUSES)}")

    note = report.draft_reply.strip()
    if not note:
        raise ValueError("Refusing to update ticket with an empty note")
    if not report.evidence:
        raise ValueError("Refusing to update: report has no evidence (guardrail)")
    if report.confidence < MIN_APPROVE_CONFIDENCE:
        raise ValueError("Refusing to update: confidence too low (guardrail)")

    async with ticket_server(read_only=False) as server:
        raw = await server.call_tool(
            "add_ticket_note",
            {"ticket_id": ticket_id, "note": note, "status": status},
        )

    result = raw.structuredContent
    if result is None:
        result = {"content": [getattr(block, "text", str(block)) for block in raw.content]}

    decide_report(report_id, "approved", decided_by)
    write_log(ticket_id, "system", "ticket_update", f"report_id={report_id} status={status}")
    return {"status": "updated", "report_id": report_id, "ticket_id": ticket_id, "result": result}


async def revise_report(
    report_id: int,
    draft_reply: str,
    revised_by: str = "human",
    on_event: OnEvent = None,
) -> dict:
    """Create a new pending version of a report with a human-edited reply.

    The edit is re-reviewed by QA, saved as a new version, and the previous
    version is marked `superseded` (history is preserved, nothing is mutated).
    """
    stored = get_triage_report(report_id)
    if not stored:
        raise ValueError(f"Report {report_id} not found")
    if stored["status"] != "pending":
        raise ValueError(f"Only pending reports can be revised (status={stored['status']})")

    reply = (draft_reply or "").strip()
    if not reply:
        raise ValueError("draft_reply must not be empty")
    if len(reply) > MAX_REPLY_CHARS:
        raise ValueError(f"draft_reply too long (max {MAX_REPLY_CHARS} chars)")

    ticket_id = stored["ticket_id"]
    report = TriageReport(**stored["report"])
    if reply == report.draft_reply.strip():
        return {
            "ticket": get_ticket(ticket_id),
            "report_id": report_id,
            "report": report.model_dump(),
            "qa": stored["qa"],
            "revised_from": report_id,
            "unchanged": True,
        }

    report.draft_reply = reply
    disable_cloud_tracing()
    _ensure_tracer()
    await _emit(on_event, "qa", 40, "QA reviewer validating edited reply")

    model = make_model()
    qa_agent = build_qa_agent(model=model)
    with trace(f"revise-report-{report_id}"):
        qa_run = await Runner.run(
            qa_agent,
            f"Review this triage report and return QAResult:\n{report.model_dump_json()}",
            max_turns=5,
        )
        qa = _clean_qa(qa_run.final_output_as(QAResult))

    new_id = save_triage_report(ticket_id, report.model_dump(), qa.model_dump())
    supersede_report(report_id)
    write_log(ticket_id, revised_by, "report_revised", f"from={report_id} to={new_id}")
    await _emit(on_event, "saved", 100, "Revision saved", report_id=new_id)
    return {
        "ticket": get_ticket(ticket_id),
        "report_id": new_id,
        "report": report.model_dump(),
        "qa": qa.model_dump(),
        "revised_from": report_id,
    }


def triage_ticket_sync(ticket_id: int) -> dict:
    return asyncio.run(triage_ticket(ticket_id))


if __name__ == "__main__":
    import json

    print(json.dumps(triage_ticket_sync(1), indent=2))
