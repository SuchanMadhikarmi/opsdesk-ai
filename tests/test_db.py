from pathlib import Path

from opsdesk.db import (
    create_ticket,
    get_ticket,
    init_db,
    list_logs,
    list_reports,
    list_tickets,
    save_triage_report,
    seed_db,
    supersede_report,
    ticket_summary,
    update_ticket,
)


def test_seed_and_list(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    init_db(db)
    seed_db(db)
    tickets = list_tickets(db_path=db)
    assert len(tickets) >= 3
    assert {t["status"] for t in tickets} <= {"open", "in_progress", "resolved"}


def test_list_by_status(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    seed_db(db)
    open_tickets = list_tickets(status="open", db_path=db)
    assert all(t["status"] == "open" for t in open_tickets)


def test_get_ticket_includes_notes(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    seed_db(db)
    ticket = get_ticket(1, db_path=db)
    assert ticket is not None
    assert isinstance(ticket["notes"], list)


def test_update_ticket_writes_note_and_log(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    seed_db(db)
    updated = update_ticket(1, status="in_progress", note="looking", db_path=db)
    assert updated is not None
    assert updated["status"] == "in_progress"
    assert len(updated["notes"]) == 1
    logs = list_logs(1, db_path=db)
    assert any(entry["kind"] == "ticket_update" for entry in logs)


def test_update_missing_ticket_returns_none(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    init_db(db)
    assert update_ticket(999, status="open", note="x", db_path=db) is None


def test_create_search_and_summary(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    seed_db(db)
    created = create_ticket("Refund stuck", "Payment captured twice", "acme", db_path=db)
    assert get_ticket(created["id"], db_path=db)["title"] == "Refund stuck"
    assert any(t["id"] == created["id"] for t in list_tickets(q="Refund", db_path=db))
    assert any(t["id"] == created["id"] for t in list_tickets(q="captured", db_path=db))
    summary = ticket_summary(db)
    assert summary["total"] >= 4
    assert summary["counts"]["open"] >= 4


def test_report_history_and_supersede(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    seed_db(db)
    base = {"severity": "high", "confidence": 0.8, "category": "checkout"}
    first = save_triage_report(1, base, {"ok": True}, db_path=db)
    second = save_triage_report(1, {**base, "confidence": 0.9}, {"ok": True}, db_path=db)
    supersede_report(first, db_path=db)
    rows = list_reports(1, db_path=db)
    by_id = {r["id"]: r for r in rows}
    assert by_id[first]["status"] == "superseded"
    assert by_id[second]["status"] == "pending"
    assert by_id[second]["confidence"] == 0.9
