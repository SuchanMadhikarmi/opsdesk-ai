# OpsDesk AI

A multi-agent support-ticket triage copilot with a human-in-the-loop approval gate, MCP tools, local LLM inference, tracing, and an evaluation harness.

The system reads a support ticket, researches runbooks and past incidents, produces a structured triage report, has a separate QA agent review it, and only then lets a human approve the customer reply and status update.

See [`docs/architecture.txt`](docs/architecture.txt) for the full architecture diagram.

## Why

Support triage is a good testbed for real agent engineering: it needs grounded evidence, structured output, least-privilege tool access, separation of concerns, an independent reviewer, and a human to authorize side effects. OpsDesk demonstrates all of these end to end.

## Architecture

- **FastAPI backend** exposes the tickets, streaming triage, report history, revision, approve, and logs endpoints.
- **React + Vite + TypeScript dashboard** drives the workflow with live triage progress, search/filter, ticket creation, report versioning, and editable replies.
- **Local Ollama** (`llama3.1:8b`) is the LLM; no paid API required.
- **MCP (Model Context Protocol)** servers provide capabilities over stdio subprocesses:
  - a custom `ticket_server` wrapping the SQLite ticket DB (read tools in triage, write tool on approval),
  - the filesystem server scoped to `runbooks/` (read-only tools).
- **Three agents**:
  - `TriageCoordinator` (turns ticket + evidence into a structured `TriageReport`),
  - `Researcher` (synthesizes evidence from retrieved runbooks; has the runbook MCP available),
  - `QAReviewer` (separate pass producing `QAResult`, one retry on failure).
- **Section-aware retrieval with embeddings**: runbooks are split by `##` heading, embedded with
  `nomic-embed-text` via Ollama, cached on disk (`data/embeddings.json`), and ranked by cosine
  similarity in code. If Ollama is unavailable it falls back to keyword-overlap scoring. If nothing
  clears the relevance threshold, the report is capped to low confidence with no evidence, so
  approval is blocked and a human must investigate. Small local models are unreliable at choosing
  tools in order, so retrieval stays code-driven (the MCP server is still available for browsing).
- **Observability**: a custom `LogTracer` (`TracingProcessor`) writes trace/span events into the `logs` table.
- **HITL + guardrails**: the write tool (`add_ticket_note`) is hidden during triage and only called by code after human approval, behind evidence/confidence/status checks.

## Flow

```
ticket -> retrieve relevant runbook SECTIONS (embeddings, cosine, in code)
       -> if no section clears the threshold: weak evidence -> confidence cap, no approval
       -> Researcher (synthesize cited evidence)
       -> TriageCoordinator -> TriageReport (structured)
        -> QAReviewer -> QAResult -> (retry once if not ok)
        -> human review in UI -> edit reply (optional) -> new version + QA re-check
           -> Approve
           -> approve_report guardrails -> add_ticket_note (ticket MCP, write) -> SQLite
           -> audit + trace logs
```

## Try a tool call

```python
# for the sensitive write, code (not the model) chooses the tool after human approval:
raw = await server.call_tool("add_ticket_note", {"ticket_id": 1, "note": "...", "status": "in_progress"})
```

## Layout

```
opsdesk-ai/
  backend/
    requirements.txt
    src/opsdesk/
      config.py models.py db.py retrieval.py
      llm.py agents.py service.py tracing.py api.py
      mcp_servers/ticket_server.py
  frontend/            React + Vite + TS
  runbooks/            markdown knowledge base
  evals/run_eval.py    evaluation harness
  tests/               pytest (db, models, retrieval, grounding, orchestration, API, guardrails)
  docker-compose.yml
```

## Run locally

### 1. Ollama

```bash
ollama pull llama3.1:8b
ollama pull nomic-embed-text   # section embeddings for retrieval
ollama serve
```

### 2. Backend

```bash
cd opsdesk-ai/backend
PYTHONPATH=src python -m uvicorn opsdesk.api:app --reload --port 8000
```

### 3. Frontend

```bash
cd opsdesk-ai/frontend
npm install
npm run dev   # http://localhost:5173 (proxies /api to :8000)
```

## API

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/health` | health check |
| GET | `/api/tickets?status=&q=` | list tickets, optionally filtered by status and search query |
| GET | `/api/tickets/summary` | total + counts per ticket status |
| POST | `/api/tickets` | create a ticket (`title`, `body`, `customer`) |
| GET | `/api/tickets/{id}` | ticket + notes |
| POST | `/api/tickets/{id}/triage` | run multi-agent triage; stores a report and returns `report_id` |
| POST | `/api/tickets/{id}/triage/stream` | same pipeline, streamed as Server-Sent Events (live progress) |
| GET | `/api/tickets/{id}/report` | latest stored report for a ticket |
| GET | `/api/tickets/{id}/reports` | report version history for a ticket |
| GET | `/api/reports/{report_id}` | a stored report (including older versions) |
| POST | `/api/reports/{report_id}/revise` | save an edited reply as a new version, re-run QA, supersede the old one |
| POST | `/api/reports/{report_id}/approve` | apply human decision by report id (writes via MCP) |
| GET | `/api/tickets/{id}/logs` | audit + trace timeline |

**Security model**

- Triage persists a report server-side. Approval references it by `report_id`, so the
  client cannot tamper with severity/confidence/reply between triage and approval.
- Revisions never mutate history: an edit creates a new `pending` version, re-runs QA, and
  marks the previous version `superseded`. Every version remains visible in the timeline.
- The write tool (`add_ticket_note`) is never exposed to an agent; only `approve_report`
  calls it, after guardrails (status whitelist, non-empty note, evidence present, min confidence).
- Set `OPSDESK_APPROVER_KEY` to require an `X-API-Key` header on approval/revise; the UI has a
  field for it. `X-Decided-By` is recorded for audit.
- A report can be decided only once (`pending -> approved|rejected`).

## Tests

```bash
cd opsdesk-ai
pytest
```

Covers DB operations (including search, summary, report history), ticket creation, report
persistence/decisions, approval guardrails (reject, idempotency, bad status, empty note, missing
evidence, low confidence), revision versioning, the SSE stream contract, section chunking,
embedding/keyword retrieval with the relevance threshold, weak-evidence confidence capping,
confidence normalization, and a fake-model end-to-end orchestration test (no Ollama required).

## Evaluation

```bash
cd opsdesk-ai
PYTHONPATH=backend/src python evals/run_eval.py --limit 3
```

Scores the labeled set in `evals/dataset.json`: QA pass rate, evidence coverage, average
confidence, severity accuracy, citation accuracy, and a simple confidence-calibration error.
Writes `evals/eval_results.json`.

## Docker

```bash
docker compose up --build
# frontend http://localhost:5173, backend http://localhost:8000
```

The backend reaches host Ollama via `host.docker.internal`. Pull both models on the host first
(`ollama pull llama3.1:8b && ollama pull nomic-embed-text`) and make sure `ollama serve` is running.

Docker containers cannot reach an Ollama bound to `127.0.0.1`. On Linux, start Ollama with
`OLLAMA_HOST=0.0.0.0:11434 ollama serve` (or apply the equivalent systemd override), and verify with
`curl http://localhost:11434/v1/models`. If you use a different host/port, set
`OPSDESK_DOCKER_OLLAMA_URL` before `docker compose up` (e.g.
`OPSDESK_DOCKER_OLLAMA_URL=http://172.17.0.1:11434/v1`); the model names are likewise overridable
with `OLLAMA_MODEL` and `OLLAMA_EMBED_MODEL`. If embeddings are unreachable, triage still works via
the keyword fallback but logs a retrieval warning.

## Design decisions

- **Code-driven orchestration**: retrieval and step order are deterministic code; the LLM only synthesizes and judges, which is far more reliable on a small local model than model-chosen tool order.
- **Read-only ticket MCP** during triage + **code-invoked write** after approval prevents side effects from model decisions.
- **Structured outputs** (`TriageReport`, `QAResult`) make outputs validated and machine-consumable; `confidence` is normalized (percent -> fraction) and `ticket_id` is enforced server-side.
- **Section-level evidence grounding**: evidence is filtered to the runbook sections actually retrieved, so the report can't cite invented sources.
- **Relevance gate**: a cosine threshold plus a code-enforced confidence cap turns "no good runbook" into a human-investigation case instead of a confident hallucination.
- **Independent QA agent** plus one retry improves reliability without unbounded loops; human edits are re-reviewed the same way.
- **Append-only report versioning**: edits create new versions and supersede the old one, preserving a complete audit trail.
- **Tracing into the DB** gives a per-ticket timeline rather than an opaque run.

## Limitations / next steps

- Severity labels are subjective and the 8B model's calibration is imperfect (see `evals/`); add a larger labeled set and tune prompts.
- The relevance threshold is tuned for this small corpus and `nomic-embed-text`; recalibrate per embedding model (`evals/`) and invalidate the cache when chunking changes.
- Add role-based auth (not just a shared approver key) and pagination for larger ticket volumes.
- Run triage in a durable jobs queue so it scales beyond a single worker and survives restarts.
