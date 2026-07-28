"""Audit record construction, append, and chain verification.

Each record is signed over its canonical serialization, and carries the signed
digest of the record before it. Alter any record and every record after it stops
verifying — tampering is not a quiet edit, it is a visible break in the chain.
"""

import json
import sqlite3

from .db import new_id
from .signing import Verification, sign_record, verify_record


def _evidence_digest(evidence: list[dict]) -> list[dict]:
    # The record commits to what the evidence *was*, by content hash. Locations
    # change; content hashes do not.
    return [{"type": item["type"], "sha256": item["sha256"]} for item in evidence]


def build_and_append(
    conn: sqlite3.Connection,
    *,
    approval_request_id: str,
    decision: str,
    decided_by: dict | None,
    comment: str | None,
    policy: dict | None,
    action: dict,
    evidence: list[dict],
    agent: dict,
    submitted_at: str,
    decided_at: str,
) -> dict:
    previous = conn.execute(
        "SELECT signed_sha256 FROM audit_records ORDER BY seq DESC LIMIT 1"
    ).fetchone()

    record = sign_record(
        {
            "audit_record_id": new_id("aud"),
            "approval_request_id": approval_request_id,
            "decision": decision,
            "decided_by": decided_by,
            "comment": comment,
            "policy": policy,
            "action": action,
            "evidence": _evidence_digest(evidence),
            "agent": agent,
            "submitted_at": submitted_at,
            "decided_at": decided_at,
            "prev_record_sha256": previous["signed_sha256"] if previous else None,
        }
    )

    conn.execute(
        """
        INSERT INTO audit_records
            (audit_record_id, approval_request_id, signed_sha256, prev_record_sha256, record_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            record["audit_record_id"],
            approval_request_id,
            record["signature"]["signed_sha256"],
            record["prev_record_sha256"],
            json.dumps(record),
        ),
    )
    return record


def fetch(conn: sqlite3.Connection, audit_record_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM audit_records WHERE audit_record_id = ?", (audit_record_id,)
    ).fetchone()


def chain_position(conn: sqlite3.Connection, seq: int) -> tuple[int, int]:
    total = conn.execute("SELECT COUNT(*) AS n FROM audit_records").fetchone()["n"]
    position = conn.execute(
        "SELECT COUNT(*) AS n FROM audit_records WHERE seq <= ?", (seq,)
    ).fetchone()["n"]
    return position, total


def verify_link(conn: sqlite3.Connection, row: sqlite3.Row) -> Verification:
    """Check this record's back-pointer against the record actually before it."""
    previous = conn.execute(
        "SELECT audit_record_id, signed_sha256 FROM audit_records WHERE seq < ? ORDER BY seq DESC LIMIT 1",
        (row["seq"],),
    ).fetchone()

    if previous is None:
        if row["prev_record_sha256"] is None:
            return Verification(True, "first record in the chain (no predecessor)")
        return Verification(False, "record claims a predecessor, but none exists")

    if row["prev_record_sha256"] != previous["signed_sha256"]:
        return Verification(False, f"chain broken: does not link to {previous['audit_record_id']}")
    return Verification(True, f"links to {previous['audit_record_id']}")


def verify_stored(conn: sqlite3.Connection, row: sqlite3.Row) -> tuple[dict, Verification, Verification]:
    record = json.loads(row["record_json"])
    return record, verify_record(record), verify_link(conn, row)
