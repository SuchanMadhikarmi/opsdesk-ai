import asyncio
import contextlib
import json
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .config import APPROVER_API_KEY
from .db import (
    create_ticket,
    get_latest_report,
    get_ticket,
    get_triage_report,
    list_logs,
    list_reports,
    list_tickets,
    seed_db,
    ticket_summary,
)
from .service import approve_report, revise_report, triage_ticket

logger = logging.getLogger("opsdesk.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed_db()
    yield


app = FastAPI(title="OpsDesk AI", version="1.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    logger.info("%s %s -> %s (%s)", request.method, request.url.path, response.status_code, request_id)
    return response


def require_approver(x_api_key: str | None = Header(default=None)) -> None:
    """If an approver key is configured, mutating endpoints require it."""
    if APPROVER_API_KEY and x_api_key != APPROVER_API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


class ApproveRequest(BaseModel):
    approved: bool = True
    status: Literal["open", "in_progress", "resolved"] = "in_progress"


class ReviseRequest(BaseModel):
    draft_reply: str = Field(min_length=1, max_length=4000)


class CreateTicketRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=10000)
    customer: str = Field(default="", max_length=120)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/tickets")
def api_list_tickets(status: str | None = None, q: str | None = None) -> list[dict]:
    return list_tickets(status=status, q=q)


@app.get("/api/tickets/summary")
def api_ticket_summary() -> dict:
    return ticket_summary()


@app.post("/api/tickets", status_code=201)
def api_create_ticket(body: CreateTicketRequest) -> dict:
    return create_ticket(title=body.title.strip(), body=body.body.strip(), customer=body.customer.strip())


@app.get("/api/tickets/{ticket_id}")
def api_get_ticket(ticket_id: int) -> dict:
    ticket = get_ticket(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return ticket


@app.get("/api/tickets/{ticket_id}/report")
def api_latest_report(ticket_id: int) -> dict:
    report = get_latest_report(ticket_id)
    if not report:
        raise HTTPException(status_code=404, detail="No triage report for this ticket yet")
    return report


@app.get("/api/tickets/{ticket_id}/reports")
def api_report_history(ticket_id: int) -> list[dict]:
    if not get_ticket(ticket_id):
        raise HTTPException(status_code=404, detail="Ticket not found")
    return list_reports(ticket_id)


@app.get("/api/tickets/{ticket_id}/logs")
def api_ticket_logs(ticket_id: int) -> list[dict]:
    return list_logs(ticket_id)


@app.get("/api/reports/{report_id}")
def api_get_report(report_id: int) -> dict:
    report = get_triage_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


@app.post("/api/tickets/{ticket_id}/triage")
async def api_triage(ticket_id: int) -> dict:
    try:
        return await triage_ticket(ticket_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/tickets/{ticket_id}/triage/stream")
async def api_triage_stream(ticket_id: int) -> StreamingResponse:
    if not get_ticket(ticket_id):
        raise HTTPException(status_code=404, detail="Ticket not found")

    async def event_stream():
        queue: asyncio.Queue[dict] = asyncio.Queue()

        async def emit(event: dict) -> None:
            await queue.put(event)

        task = asyncio.create_task(triage_ticket(ticket_id, on_event=emit))
        try:
            while not (task.done() and queue.empty()):
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=10)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield _sse(event)
            result = await task
            yield _sse({"stage": "complete", "progress": 100, "message": "Triage complete", "result": result})
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced to the client as an SSE error event
            logger.exception("Streaming triage failed for ticket %s", ticket_id)
            yield _sse({"stage": "error", "message": str(exc)})
        finally:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@app.post("/api/reports/{report_id}/approve")
async def api_approve(
    report_id: int,
    body: ApproveRequest,
    _: None = Depends(require_approver),
    x_decided_by: str | None = Header(default=None),
) -> dict:
    try:
        return await approve_report(
            report_id,
            body.approved,
            body.status,
            decided_by=x_decided_by or "human",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/reports/{report_id}/revise")
async def api_revise(
    report_id: int,
    body: ReviseRequest,
    _: None = Depends(require_approver),
    x_decided_by: str | None = Header(default=None),
) -> dict:
    try:
        return await revise_report(
            report_id,
            body.draft_reply,
            revised_by=x_decided_by or "human",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("opsdesk.api:app", host="0.0.0.0", port=8000, reload=True)
