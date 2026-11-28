"""Local record of everything AutoListing created (or updated) in the CRM.

Used to (1) recognise ads that were already added in an earlier run and (2) allow safe
clean-up: the app can only ever delete CRM records that it created and recorded here
(``action = 'created'``). Rows with ``action = 'updated'`` record an update of a listing that
already existed: they are never deleted from the CRM.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .config import DATA_DIR

_SCHEMA = """
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT NOT NULL,
    source TEXT,
    source_url TEXT,
    summary TEXT,
    owner TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    error TEXT,
    crm_listing_id INTEGER,
    crm_listing_code TEXT,
    crm_customer_id INTEGER,
    customer_created INTEGER NOT NULL DEFAULT 0,
    photos INTEGER NOT NULL DEFAULT 0,
    test_run INTEGER NOT NULL DEFAULT 0,
    action TEXT NOT NULL DEFAULT 'created',
    job_id TEXT,
    created_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_submissions_uid ON submissions(uid);
-- Bulk changes made with the bulk editor (app/bulk.py): one row per record changed, with the values before.
CREATE TABLE IF NOT EXISTS bulk_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    target TEXT NOT NULL,            -- 'listing' | 'contact'
    crm_id INTEGER,
    crm_code TEXT,
    before TEXT,
    after TEXT,
    status TEXT NOT NULL,            -- 'done' | 'failed' | 'dry_run'
    error TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bulk_batch ON bulk_changes(batch_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Ledger:
    def __init__(self, path: Optional[Path] = None):
        self.path = path or (DATA_DIR / "ledger.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as db:
            db.executescript(_SCHEMA)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(submissions)")}
            if "action" not in columns:  # ledgers from before updates existed
                db.execute("ALTER TABLE submissions ADD COLUMN action TEXT NOT NULL DEFAULT 'created'")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def start(self, *, uid: str, source: str, source_url: str, summary: str, owner: str, job_id: str,
              test_run: bool, action: str = "created") -> int:
        with self._lock, self._connect() as db:
            cur = db.execute(
                "INSERT INTO submissions (uid, source, source_url, summary, owner, status, job_id, test_run, action,"
                " created_at) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)",
                (uid, source, source_url, summary, owner, job_id, int(test_run), action, _now()),
            )
            return int(cur.lastrowid)

    def update(self, row_id: int, **fields) -> None:
        allowed = {"status", "error", "crm_listing_id", "crm_listing_code", "crm_customer_id", "customer_created", "photos"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._lock, self._connect() as db:
            db.execute(f"UPDATE submissions SET {cols} WHERE id = ?", (*fields.values(), row_id))

    def mark_deleted(self, row_id: int) -> None:
        with self._lock, self._connect() as db:
            db.execute("UPDATE submissions SET deleted_at = ?, status = 'deleted' WHERE id = ?", (_now(), row_id))

    def mark_listing_deleted(self, crm_listing_id: int) -> None:
        """Every row about a CRM listing that was just deleted (its creation and any updates)."""
        with self._lock, self._connect() as db:
            db.execute("UPDATE submissions SET deleted_at = ?, status = 'deleted' WHERE crm_listing_id = ?"
                       " AND deleted_at IS NULL", (_now(), crm_listing_id))

    def active_submission(self, uid: str) -> Optional[dict]:
        """The live CRM listing created (or updated) from this ad, if any."""
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT * FROM submissions WHERE uid = ? AND deleted_at IS NULL"
                " AND crm_listing_id IS NOT NULL ORDER BY id DESC LIMIT 1",
                (uid,),
            ).fetchone()
            return dict(row) if row else None

    def get(self, row_id: int) -> Optional[dict]:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT * FROM submissions WHERE id = ?", (row_id,)).fetchone()
            return dict(row) if row else None

    def list(self, limit: int = 300, include_deleted: bool = False) -> list[dict]:
        query = "SELECT * FROM submissions"
        if not include_deleted:
            query += " WHERE deleted_at IS NULL"
        query += " ORDER BY id DESC LIMIT ?"
        with self._lock, self._connect() as db:
            return [dict(r) for r in db.execute(query, (limit,)).fetchall()]

    def log_bulk(self, *, batch_id: str, operation: str, target: str, crm_id: Optional[int], crm_code: Optional[str],
                 before: str, after: str, status: str, error: Optional[str] = None) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                "INSERT INTO bulk_changes (batch_id, operation, target, crm_id, crm_code, before, after, status, error,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (batch_id, operation, target, crm_id, crm_code, before, after, status, error, _now()),
            )

    def bulk_list(self, limit: int = 500) -> list[dict]:
        with self._lock, self._connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM bulk_changes ORDER BY id DESC LIMIT ?", (limit,))]

    def customer_still_used(self, customer_id: int, exclude_row: int) -> bool:
        """True when another live listing we created points to the same contact."""
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT 1 FROM submissions WHERE crm_customer_id = ? AND id != ? AND deleted_at IS NULL"
                " AND crm_listing_id IS NOT NULL LIMIT 1",
                (customer_id, exclude_row),
            ).fetchone()
            return row is not None


ledger = Ledger()
