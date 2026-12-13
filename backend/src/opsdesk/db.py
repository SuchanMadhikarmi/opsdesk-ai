import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .config import DB_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    with connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                customer TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ticket_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id INTEGER NOT NULL,
                note TEXT NOT NULL,
                author TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(ticket_id) REFERENCES tickets(id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id INTEGER,
                actor TEXT NOT NULL,
                kind TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS triage_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id INTEGER NOT NULL,
                report_json TEXT NOT NULL,
                qa_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                decided_by TEXT,
                created_at TEXT NOT NULL,
                decided_at TEXT,
                FOREIGN KEY(ticket_id) REFERENCES tickets(id)
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_ticket ON ticket_notes(ticket_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_logs_ticket ON logs(ticket_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_reports_ticket ON triage_reports(ticket_id, id)")


def seed_db(db_path: Path = DB_PATH) -> None:
    init_db(db_path)
    now = _now()
    samples = [
        ("Checkout returns 500 for EU users", "Since 10:00 UTC EU customers get HTTP 500 on checkout. US works. Error: NullReference in PaymentService.", "acme-eu", "open"),
        ("Password reset email not arriving", "Multiple users report reset emails never arrive. No bounce. Started after mail template deploy.", "contoso", "open"),
        ("Mobile app crashes on launch (Android 14)", "App crashes immediately on Android 14 devices. Stacktrace shows missing permission for notifications.", "globex", "open"),
    ]
    with connect(db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        if count == 0:
            for title, body, customer, status in samples:
                conn.execute(
                    "INSERT INTO tickets(title, body, customer, status, created_at) VALUES (?,?,?,?,?)",
                    (title, body, customer, status, now),
                )


def row_to_dict(row):
    return dict(row) if row is not None else None


def create_ticket(
    title: str,
    body: str,
    customer: str = "",
    status: str = "open",
    db_path: Path = DB_PATH,
) -> dict:
    init_db(db_path)
    with connect(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO tickets(title, body, customer, status, created_at) VALUES (?,?,?,?,?)",
            (title, body, customer, status, _now()),
        )
        ticket_id = int(cursor.lastrowid)
        conn.execute(
            "INSERT INTO logs(ticket_id, actor, kind, message, created_at) VALUES (?,?,?,?,?)",
            (ticket_id, "reporter", "ticket_created", title, _now()),
        )
    return get_ticket(ticket_id, db_path)


def list_tickets(status: str | None = None, q: str | None = None, db_path: Path = DB_PATH) -> list[dict]:
    init_db(db_path)
    clauses: list[str] = []
    params: list = []
    if status:
        clauses.append("status=?")
        params.append(status)
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(title LIKE ? OR body LIKE ? OR customer LIKE ?)")
        params.extend([like, like, like])
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with connect(db_path) as conn:
        rows = conn.execute(f"SELECT * FROM tickets{where} ORDER BY id DESC", params).fetchall()
        return [dict(r) for r in rows]


def ticket_summary(db_path: Path = DB_PATH) -> dict:
    init_db(db_path)
    with connect(db_path) as conn:
        rows = conn.execute("SELECT status, COUNT(*) AS count FROM tickets GROUP BY status").fetchall()
        counts = {r["status"]: int(r["count"]) for r in rows}
        total = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
    return {"total": int(total), "counts": counts}


def get_ticket(ticket_id: int, db_path: Path = DB_PATH) -> dict | None:
    init_db(db_path)
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
        ticket = row_to_dict(row)
        if not ticket:
            return None
        notes = conn.execute(
            "SELECT note, author, created_at FROM ticket_notes WHERE ticket_id=? ORDER BY id DESC",
            (ticket_id,),
        ).fetchall()
        ticket["notes"] = [dict(n) for n in notes]
        return ticket


def update_ticket(ticket_id: int, status: str, note: str, author: str = "coordinator", db_path: Path = DB_PATH) -> dict | None:
    init_db(db_path)
    now = _now()
    with connect(db_path) as conn:
        exists = conn.execute("SELECT id FROM tickets WHERE id=?", (ticket_id,)).fetchone()
        if not exists:
            return None
        conn.execute("UPDATE tickets SET status=? WHERE id=?", (status, ticket_id))
        conn.execute(
            "INSERT INTO ticket_notes(ticket_id, note, author, created_at) VALUES (?,?,?,?)",
            (ticket_id, note, author, now),
        )
        conn.execute(
            "INSERT INTO logs(ticket_id, actor, kind, message, created_at) VALUES (?,?,?,?,?)",
            (ticket_id, author, "ticket_update", f"status={status}", now),
        )
    return get_ticket(ticket_id, db_path)


def write_log(ticket_id: int | None, actor: str, kind: str, message: str, db_path: Path = DB_PATH) -> None:
    init_db(db_path)
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO logs(ticket_id, actor, kind, message, created_at) VALUES (?,?,?,?,?)",
            (ticket_id, actor, kind, message, _now()),
        )


def list_logs(ticket_id: int | None = None, db_path: Path = DB_PATH) -> list[dict]:
    init_db(db_path)
    with connect(db_path) as conn:
        if ticket_id is None:
            rows = conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 200").fetchall()
        else:
            rows = conn.execute("SELECT * FROM logs WHERE ticket_id=? ORDER BY id DESC LIMIT 200", (ticket_id,)).fetchall()
        return [dict(r) for r in rows]


def save_triage_report(ticket_id: int, report: dict, qa: dict, db_path: Path = DB_PATH) -> int:
    """Persist a triage report server-side so approval can reference it by id."""
    init_db(db_path)
    with connect(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO triage_reports(ticket_id, report_json, qa_json, status, created_at) VALUES (?,?,?,?,?)",
            (ticket_id, json.dumps(report), json.dumps(qa), "pending", _now()),
        )
        report_id = int(cursor.lastrowid)
        conn.execute(
            "INSERT INTO logs(ticket_id, actor, kind, message, created_at) VALUES (?,?,?,?,?)",
            (ticket_id, "system", "report_saved", f"report_id={report_id}", _now()),
        )
        return report_id


def get_triage_report(report_id: int, db_path: Path = DB_PATH) -> dict | None:
    init_db(db_path)
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM triage_reports WHERE id=?", (report_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["report"] = json.loads(data.pop("report_json"))
        data["qa"] = json.loads(data.pop("qa_json"))
        return data


def get_latest_report(ticket_id: int, db_path: Path = DB_PATH) -> dict | None:
    init_db(db_path)
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT id FROM triage_reports WHERE ticket_id=? ORDER BY id DESC LIMIT 1",
            (ticket_id,),
        ).fetchone()
        if not row:
            return None
        return get_triage_report(int(row["id"]), db_path)


def list_reports(ticket_id: int, limit: int = 50, db_path: Path = DB_PATH) -> list[dict]:
    """Lightweight report history (newest first) for a ticket timeline."""
    init_db(db_path)
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, status, created_at, decided_at, decided_by, report_json, qa_json "
            "FROM triage_reports WHERE ticket_id=? ORDER BY id DESC LIMIT ?",
            (ticket_id, limit),
        ).fetchall()
    out: list[dict] = []
    for row in rows:
        report = json.loads(row["report_json"])
        qa = json.loads(row["qa_json"])
        out.append(
            {
                "id": int(row["id"]),
                "status": row["status"],
                "created_at": row["created_at"],
                "decided_at": row["decided_at"],
                "decided_by": row["decided_by"],
                "severity": report.get("severity"),
                "confidence": report.get("confidence"),
                "category": report.get("category"),
                "qa_ok": qa.get("ok"),
            }
        )
    return out


def supersede_report(report_id: int, db_path: Path = DB_PATH) -> None:
    """Retire a pending report version in favour of a newer revision."""
    init_db(db_path)
    with connect(db_path) as conn:
        row = conn.execute("SELECT ticket_id, status FROM triage_reports WHERE id=?", (report_id,)).fetchone()
        if not row or row["status"] != "pending":
            return
        conn.execute("UPDATE triage_reports SET status='superseded', decided_at=? WHERE id=?", (_now(), report_id))
        conn.execute(
            "INSERT INTO logs(ticket_id, actor, kind, message, created_at) VALUES (?,?,?,?,?)",
            (row["ticket_id"], "system", "report_superseded", f"report_id={report_id}", _now()),
        )


def decide_report(report_id: int, decision: str, decided_by: str, db_path: Path = DB_PATH) -> dict | None:
    """Mark a stored report approved/rejected. Returns the updated row or None."""
    init_db(db_path)
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM triage_reports WHERE id=?", (report_id,)).fetchone()
        if not row:
            return None
        if row["status"] != "pending":
            return get_triage_report(report_id, db_path)
        conn.execute(
            "UPDATE triage_reports SET status=?, decided_by=?, decided_at=? WHERE id=?",
            (decision, decided_by, _now(), report_id),
        )
        conn.execute(
            "INSERT INTO logs(ticket_id, actor, kind, message, created_at) VALUES (?,?,?,?,?)",
            (row["ticket_id"], decided_by, "report_decision", f"report_id={report_id} decision={decision}", _now()),
        )
    return get_triage_report(report_id, db_path)
