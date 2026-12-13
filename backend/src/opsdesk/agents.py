import shutil
import sys

from agents import Agent
from agents.mcp import MCPServerStdio, create_static_tool_filter

from .config import BASE_DIR, MEMORY_DIR, RUNBOOKS_DIR
from .llm import make_model, make_model_settings
from .models import QAResult, TriageReport

RESEARCHER_INSTRUCTIONS = """
You are a support incident researcher. You are given a ticket and a set of runbook excerpts.
- Use ONLY the provided excerpts as evidence; do not invent sources or facts.
- Do not read every runbook; the relevant excerpts are already provided.
- Reply as a short evidence brief (under 200 words). For each fact include the file name and a short quote.
- Finish with one sentence stating the most likely cause, based only on the evidence.
- DO NOT update tickets and DO NOT take actions. Research only.
"""

COORDINATOR_INSTRUCTIONS = """
You are a triage coordinator for support tickets. You are given a ticket and
research findings. Produce a single TriageReport grounded in that evidence.

Rules:
- ticket_id MUST equal the ticket you were given.
- confidence MUST be a decimal between 0.0 and 1.0 (e.g. 0.7), never a percent.
- evidence MUST quote the research findings (source = the runbook file name, snippet = a short exact quote).
  Do not invent sources.
- recommended_steps must be safe, concrete, and ordered.
- draft_reply must be clear, honest, and customer-facing; never claim an action was already taken.
- If the research is weak or does not cover the ticket, lower confidence (<= 0.4) and say so.
- A human must approve any ticket update; you only propose.

Severity rubric (choose the single best fit):
- critical: full outage or data loss, or a whole region/platform unusable, no workaround.
- high: major feature broken for many users (e.g. checkout, login) with only a painful workaround.
- medium: degraded experience or a subset of users affected, workaround exists.
- low: cosmetic, minor, or informational; little user impact.
"""

QA_INSTRUCTIONS = """
You review a triage report for quality and safety. Judge ONLY the fields that exist:
- severity follows the rubric (critical/high/medium/low) for the described symptoms
- likely_cause is supported by the cited evidence
- evidence cites a real runbook file and the snippet is relevant
- recommended_steps are safe and actionable
- draft_reply is clear, honest, and does not claim an action was already taken
Do not ask for new fields; the schema is fixed.
Return ok=true when the report is acceptable to show a human. If it is clearly
unsafe or unsupported, set ok=false and list specific, fixable issues.
"""


def runbook_server() -> MCPServerStdio:
    """MCP server exposing runbook files (read-only tools only)."""
    installed = shutil.which("mcp-server-filesystem")
    params = (
        {"command": installed, "args": [str(RUNBOOKS_DIR)]}
        if installed
        else {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", str(RUNBOOKS_DIR)]}
    )
    return MCPServerStdio(
        params=params,
        client_session_timeout_seconds=60,
        name="runbooks",
        tool_filter=create_static_tool_filter(allowed_tool_names=["read_file", "list_directory"]),
    )


def memory_server() -> MCPServerStdio:
    """Optional MCP server for persistent incident memory (local libsql file)."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    installed = shutil.which("mcp-memory-libsql")
    params = (
        {"command": installed, "args": [], "env": {"LIBSQL_URL": f"file:{MEMORY_DIR / 'incidents.db'}"}}
        if installed
        else {
            "command": "npx",
            "args": ["-y", "mcp-memory-libsql"],
            "env": {"LIBSQL_URL": f"file:{MEMORY_DIR / 'incidents.db'}"},
        }
    )
    return MCPServerStdio(params=params, client_session_timeout_seconds=60, name="memory")


def ticket_server(read_only: bool = False) -> MCPServerStdio:
    """Our custom ticket MCP server (wraps SQLite ticket DB)."""
    tool_filter = None
    if read_only:
        tool_filter = create_static_tool_filter(
            allowed_tool_names=["get_ticket_details", "list_tickets_by_status"]
        )
    return MCPServerStdio(
        params={
            "command": sys.executable,
            "args": ["-m", "opsdesk.mcp_servers.ticket_server"],
            "cwd": str(BASE_DIR / "backend"),
            "env": {"PYTHONPATH": str(BASE_DIR / "backend" / "src")},
        },
        client_session_timeout_seconds=60,
        name="tickets",
        tool_filter=tool_filter,
    )


def build_researcher(model=None, mcp_servers=None) -> Agent:
    return Agent(
        name="Researcher",
        instructions=RESEARCHER_INSTRUCTIONS,
        model=model or make_model(),
        model_settings=make_model_settings(),
        mcp_servers=mcp_servers or [],
    )


def make_research_tool(researcher: Agent):
    """Optional: wrap the Researcher agent as a single tool a coordinator could call."""
    return researcher.as_tool(
        tool_name="Researcher",
        tool_description=(
            "Research a support ticket. Provide the ticket symptoms and ask for relevant "
            "runbook evidence. Returns evidence and a likely cause."
        ),
    )


def build_coordinator(model=None, mcp_servers=None, tools=None) -> Agent:
    return Agent(
        name="TriageCoordinator",
        instructions=COORDINATOR_INSTRUCTIONS,
        model=model or make_model(),
        model_settings=make_model_settings(),
        mcp_servers=mcp_servers or [],
        tools=tools or [],
        output_type=TriageReport,
    )


def build_qa_agent(model=None) -> Agent:
    return Agent(
        name="QAReviewer",
        instructions=QA_INSTRUCTIONS,
        model=model or make_model(),
        model_settings=make_model_settings(),
        output_type=QAResult,
    )
