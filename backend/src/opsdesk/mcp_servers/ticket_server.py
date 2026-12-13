from mcp.server.fastmcp import FastMCP

from opsdesk.db import get_ticket, list_tickets, seed_db, update_ticket

mcp = FastMCP("ticket_server")


@mcp.tool()
async def get_ticket_details(ticket_id: int) -> dict:
    """Get a support ticket by id, including its notes.
    Args:
        ticket_id: The numeric ticket id.
    """
    ticket = get_ticket(ticket_id)
    if ticket is None:
        return {"error": f"Ticket {ticket_id} not found"}
    return ticket


@mcp.tool()
async def list_tickets_by_status(status: str = "open") -> list[dict]:
    """List tickets by status.
    Args:
        status: Ticket status to filter by: open, in_progress, or resolved.
    """
    return list_tickets(status=status)


@mcp.tool()
async def add_ticket_note(ticket_id: int, note: str, status: str = "in_progress") -> dict:
    """Add a triage note and update a ticket's status. SENSITIVE: only call after human approval.
    Args:
        ticket_id: The numeric ticket id.
        note: The triage note / reply to record on the ticket.
        status: New status for the ticket: open, in_progress, or resolved.
    """
    result = update_ticket(ticket_id=ticket_id, status=status, note=note, author="coordinator")
    if result is None:
        return {"error": f"Ticket {ticket_id} not found"}
    return result


@mcp.resource("tickets://{ticket_id}")
async def ticket_resource(ticket_id: str) -> str:
    """Read a ticket as a resource by URI."""
    ticket = get_ticket(int(ticket_id))
    return str(ticket) if ticket else "not found"


if __name__ == "__main__":
    seed_db()
    mcp.run(transport="stdio")
