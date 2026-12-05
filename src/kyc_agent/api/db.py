import json
import sqlite3
import threading
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_id         TEXT PRIMARY KEY,
    status          TEXT NOT NULL,
    review_type     TEXT,
    pending_payload TEXT,
    created_by      TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc     TEXT NOT NULL,
    case_id    TEXT NOT NULL,
    actor_id   TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    event_type TEXT NOT NULL,
    detail     TEXT NOT NULL
);

-- Customer chat: the document text and answers collected so far (one draft per customer),
-- the readable conversation, and requests for a human. Personal data lives here, so a real
-- deployment encrypts this database and sets a retention period.
CREATE TABLE IF NOT EXISTS customer_drafts (
    customer_id      TEXT PRIMARY KEY,
    ocr_text         TEXT,
    application_json TEXT NOT NULL DEFAULT '{}',
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT NOT NULL,
    role        TEXT NOT NULL,
    content     TEXT NOT NULL,
    ts_utc      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handoffs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT NOT NULL,
    reason      TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

-- The database itself refuses to change or delete audit history.
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;

CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AppDB:
    """The application's system of record: case index + audit trail.

    Separate from the LangGraph checkpoint database on purpose: checkpoints are
    workflow internals, this is what the business and auditors query.
    """

    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock, self.conn:
            self.conn.executescript(SCHEMA)

    def create_case(self, case_id: str, created_by: str) -> None:
        now = utc_now()
        with self.lock, self.conn:
            self.conn.execute(
                "INSERT INTO cases (case_id, status, created_by, created_at, updated_at) "
                "VALUES (?, 'processing', ?, ?, ?)",
                (case_id, created_by, now, now),
            )

    def set_case_state(self, case_id: str, status: str,
                       review_type: str | None = None,
                       pending_payload: dict | None = None) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "UPDATE cases SET status=?, review_type=?, pending_payload=?, updated_at=? "
                "WHERE case_id=?",
                (status, review_type,
                 json.dumps(pending_payload) if pending_payload else None,
                 utc_now(), case_id),
            )

    def claim_for_decision(self, case_id: str) -> bool:
        """Atomic: only one reviewer can move a case from pending_review to deciding."""
        with self.lock, self.conn:
            cur = self.conn.execute(
                "UPDATE cases SET status='deciding', updated_at=? "
                "WHERE case_id=? AND status='pending_review'",
                (utc_now(), case_id),
            )
            return cur.rowcount == 1

    def release_claim(self, case_id: str) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "UPDATE cases SET status='pending_review', updated_at=? "
                "WHERE case_id=? AND status='deciding'",
                (utc_now(), case_id),
            )

    def record_event(self, case_id: str, actor_id: str, actor_role: str,
                     event_type: str, detail: dict | None = None) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "INSERT INTO audit_events (ts_utc, case_id, actor_id, actor_role, event_type, detail) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (utc_now(), case_id, actor_id, actor_role, event_type, json.dumps(detail or {})),
            )

    def get_case(self, case_id: str) -> dict | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        return dict(row) if row else None

    def list_pending(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM cases WHERE status='pending_review' ORDER BY created_at"
            ).fetchall()
        return [dict(r) for r in rows]

    def list_cases(self, limit: int = 200, created_by: str | None = None) -> list[dict]:
        """Newest first. No personal data lives in the cases table, only ids, status and times."""
        sql = ("SELECT case_id, status, review_type, created_by, created_at, updated_at FROM cases"
               + (" WHERE created_by=?" if created_by else "") + " ORDER BY created_at DESC, rowid DESC LIMIT ?")
        args = ((created_by,) if created_by else ()) + (limit,)
        with self.lock:
            rows = self.conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def audit_trail(self, case_id: str) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT ts_utc, actor_id, actor_role, event_type, detail "
                "FROM audit_events WHERE case_id=? ORDER BY id", (case_id,)
            ).fetchall()
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]

    # ------------------------------------------------------------ customer chat

    def save_document_text(self, customer_id: str, ocr_text: str) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "INSERT INTO customer_drafts (customer_id, ocr_text, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(customer_id) DO UPDATE SET ocr_text=excluded.ocr_text, "
                "updated_at=excluded.updated_at", (customer_id, ocr_text, utc_now()))

    def merge_application(self, customer_id: str, fields: dict) -> dict:
        """Adds the given fields to the customer's draft answers and returns all of them."""
        with self.lock, self.conn:
            row = self.conn.execute("SELECT application_json FROM customer_drafts "
                                    "WHERE customer_id=?", (customer_id,)).fetchone()
            current = json.loads(row["application_json"]) if row else {}
            current.update(fields)
            self.conn.execute(
                "INSERT INTO customer_drafts (customer_id, application_json, updated_at) "
                "VALUES (?, ?, ?) ON CONFLICT(customer_id) DO UPDATE SET "
                "application_json=excluded.application_json, updated_at=excluded.updated_at",
                (customer_id, json.dumps(current), utc_now()))
        return current

    def get_draft(self, customer_id: str) -> dict:
        with self.lock:
            row = self.conn.execute("SELECT * FROM customer_drafts WHERE customer_id=?",
                                    (customer_id,)).fetchone()
        if row is None:
            return {"ocr_text": None, "application": {}}
        return {"ocr_text": row["ocr_text"], "application": json.loads(row["application_json"])}

    def clear_document(self, customer_id: str) -> None:
        with self.lock, self.conn:
            self.conn.execute("UPDATE customer_drafts SET ocr_text=NULL, updated_at=? "
                              "WHERE customer_id=?", (utc_now(), customer_id))

    def latest_case_for(self, customer_id: str) -> dict | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM cases WHERE created_by=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (customer_id,)).fetchone()
        return dict(row) if row else None

    def count_cases_for(self, customer_id: str) -> int:
        with self.lock:
            return self.conn.execute("SELECT COUNT(*) FROM cases WHERE created_by=?",
                                     (customer_id,)).fetchone()[0]

    def add_chat_message(self, customer_id: str, role: str, content: str) -> None:
        with self.lock, self.conn:
            self.conn.execute("INSERT INTO chat_messages (customer_id, role, content, ts_utc) "
                              "VALUES (?, ?, ?, ?)", (customer_id, role, content, utc_now()))

    def recent_messages(self, customer_id: str, limit: int = 20) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT role, content FROM chat_messages WHERE customer_id=? "
                "ORDER BY id DESC LIMIT ?", (customer_id, limit)).fetchall()
        return [dict(r) for r in reversed(rows)]

    def add_handoff(self, customer_id: str, reason: str) -> int:
        with self.lock, self.conn:
            cur = self.conn.execute("INSERT INTO handoffs (customer_id, reason, created_at) "
                                    "VALUES (?, ?, ?)", (customer_id, reason, utc_now()))
            return cur.lastrowid

    def list_handoffs(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM handoffs ORDER BY id DESC LIMIT 100").fetchall()
        return [dict(r) for r in rows]
