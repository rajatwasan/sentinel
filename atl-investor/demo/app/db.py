"""SQLite storage. Audit records are append-only, enforced by triggers."""

import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from . import config

# No 0/1/l/o — these get read aloud on screen shares.
_ID_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"

SCHEMA = """
CREATE TABLE IF NOT EXISTS approval_requests (
    id                TEXT PRIMARY KEY,
    status            TEXT NOT NULL,
    policy_id         TEXT,
    policy_version    INTEGER,
    required_role     TEXT,
    agent_json        TEXT NOT NULL,
    action_json       TEXT NOT NULL,
    evidence_json     TEXT NOT NULL,
    decision_json     TEXT,
    audit_record_id   TEXT,
    submitted_at      TEXT NOT NULL,
    expires_at        TEXT
);

CREATE TABLE IF NOT EXISTS audit_records (
    seq                 INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_record_id     TEXT UNIQUE NOT NULL,
    approval_request_id TEXT NOT NULL,
    signed_sha256       TEXT NOT NULL,
    prev_record_sha256  TEXT,
    record_json         TEXT NOT NULL
);

-- Append-only is a storage property here, not a convention someone has to honour.
CREATE TRIGGER IF NOT EXISTS audit_records_no_update
BEFORE UPDATE ON audit_records
BEGIN
    SELECT RAISE(ABORT, 'audit_records is append-only: updates are refused');
END;

CREATE TRIGGER IF NOT EXISTS audit_records_no_delete
BEFORE DELETE ON audit_records
BEGIN
    SELECT RAISE(ABORT, 'audit_records is append-only: deletes are refused');
END;
"""


def connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def new_id(prefix: str) -> str:
    return prefix + "_" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(6))


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def to_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def from_iso(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def hours_from_now(hours: int) -> datetime:
    return utcnow() + timedelta(hours=hours)
