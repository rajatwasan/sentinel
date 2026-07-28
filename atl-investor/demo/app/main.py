"""Sentinel — human-in-the-loop approval API.

The four endpoints in spec.md §1 and nothing more:

    POST /v1/approval-requests
    GET  /v1/approval-requests/{id}
    POST /v1/approval-requests/{id}/decide
    GET  /v1/audit-records/{id}

Plus the approver web view: static files at /, and GET /ui/queue to populate the
pending list. /ui/queue is a convenience for the browser page, deliberately kept
outside /v1 so the specified API surface stays exactly four endpoints.
"""

import json
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import audit, config
from .db import connect, from_iso, hours_from_now, init_db, new_id, to_iso, utcnow
from .policy import Policy, evaluate, load_policies
from .schemas import CreateApprovalRequest, DecideRequest
from .signing import ensure_keypair, public_key_b64

POLICIES: list[Policy] = []

TERMINAL_STATES = {"approved", "denied", "auto_approved"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    global POLICIES
    init_db()
    ensure_keypair()
    POLICIES = load_policies()

    print("─" * 68, flush=True)
    print("  Sentinel — human-in-the-loop approval API", flush=True)
    print(f"  Approver view : http://localhost:8080/", flush=True)
    print(f"  API base      : {config.API_BASE}", flush=True)
    print(f"  API key       : {config.API_KEY}   (static, demo only)", flush=True)
    print(f"  Policies      : {len(POLICIES)} loaded from {config.POLICY_PATH.name}", flush=True)
    for policy in POLICIES:
        print(f"      {policy.policy_id} v{policy.version} -> {policy.role}", flush=True)
    print(f"  Audit key     : {config.KEY_ID} Ed25519 {public_key_b64()}", flush=True)
    print(f"  Public key    : {config.PUBLIC_KEY_PATH}", flush=True)
    print("─" * 68, flush=True)
    yield


app = FastAPI(
    title="Sentinel Approval API",
    description="Human-in-the-loop approval for AI agents taking financial actions.",
    version="0.1.0",
    lifespan=lifespan,
)

templates = Jinja2Templates(directory=str(config.TEMPLATE_DIR))
app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")


def require_api_key(
    authorization: str | None = Header(default=None),
    key: str | None = Query(default=None),
) -> None:
    """Static bearer key. Also accepted as ?key= so a browser can open the
    examiner view without a header. Demo-only; this is not a security boundary."""
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif key:
        token = key
    if token != config.API_KEY:
        raise HTTPException(status_code=401, detail="missing or invalid API key")


# ── serialization ────────────────────────────────────────────────────────────


def _policy_reference(row) -> dict | None:
    if not row["policy_id"]:
        return None
    return {"policy_id": row["policy_id"], "version": row["policy_version"]}


def _to_response(row) -> dict:
    return {
        "id": row["id"],
        "status": row["status"],
        "policy": _policy_reference(row),
        "required_role": row["required_role"],
        "agent": json.loads(row["agent_json"]),
        "action": json.loads(row["action_json"]),
        "evidence": json.loads(row["evidence_json"]),
        "decision": json.loads(row["decision_json"]) if row["decision_json"] else None,
        "audit_record_id": row["audit_record_id"],
        "submitted_at": row["submitted_at"],
        "expires_at": row["expires_at"],
    }


def _load_request(conn, request_id: str):
    row = conn.execute("SELECT * FROM approval_requests WHERE id = ?", (request_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"no approval request {request_id}")
    return _apply_expiry(conn, row)


def _apply_expiry(conn, row):
    """Expiry is evaluated on read. A pending request past its deadline is expired."""
    if row["status"] != "pending" or not row["expires_at"]:
        return row
    if utcnow() < from_iso(row["expires_at"]):
        return row
    conn.execute("UPDATE approval_requests SET status = 'expired' WHERE id = ?", (row["id"],))
    return conn.execute("SELECT * FROM approval_requests WHERE id = ?", (row["id"],)).fetchone()


# ── the four endpoints ───────────────────────────────────────────────────────


@app.post("/v1/approval-requests", status_code=201, dependencies=[Depends(require_api_key)])
def create_approval_request(body: CreateApprovalRequest):
    """An agent proposes an action. It does not execute it."""
    agent = body.agent.model_dump()
    action = body.action.model_dump()
    evidence = [item.model_dump() for item in body.evidence]

    submitted_at = to_iso(utcnow())
    request_id = new_id("apr")
    policy = evaluate(POLICIES, action)

    with connect() as conn:
        if policy is None:
            # No policy matched: no human required. Recorded anyway, so the audit
            # log shows by whose rules nobody was asked.
            record = audit.build_and_append(
                conn,
                approval_request_id=request_id,
                decision="auto_approved",
                decided_by=None,
                comment=None,
                policy=None,
                action=action,
                evidence=evidence,
                agent=agent,
                submitted_at=submitted_at,
                decided_at=submitted_at,
            )
            conn.execute(
                """INSERT INTO approval_requests
                   (id, status, policy_id, policy_version, required_role, agent_json,
                    action_json, evidence_json, decision_json, audit_record_id,
                    submitted_at, expires_at)
                   VALUES (?, 'auto_approved', NULL, NULL, NULL, ?, ?, ?, NULL, ?, ?, NULL)""",
                (
                    request_id,
                    json.dumps(agent),
                    json.dumps(action),
                    json.dumps(evidence),
                    record["audit_record_id"],
                    submitted_at,
                ),
            )
            return {
                "id": request_id,
                "status": "auto_approved",
                "policy": None,
                "required_role": None,
                "audit_record_id": record["audit_record_id"],
                "submitted_at": submitted_at,
                "expires_at": None,
            }

        expires_at = to_iso(hours_from_now(policy.timeout_hours))
        conn.execute(
            """INSERT INTO approval_requests
               (id, status, policy_id, policy_version, required_role, agent_json,
                action_json, evidence_json, decision_json, audit_record_id,
                submitted_at, expires_at)
               VALUES (?, 'pending', ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)""",
            (
                request_id,
                policy.policy_id,
                policy.version,
                policy.role,
                json.dumps(agent),
                json.dumps(action),
                json.dumps(evidence),
                submitted_at,
                expires_at,
            ),
        )

    return {
        "id": request_id,
        "status": "pending",
        "policy": policy.reference(),
        "required_role": policy.role,
        "audit_record_id": None,
        "submitted_at": submitted_at,
        "expires_at": expires_at,
    }


@app.get("/v1/approval-requests/{request_id}", dependencies=[Depends(require_api_key)])
def get_approval_request(request_id: str):
    """What the reviewer reads before deciding, and what the agent polls after."""
    with connect() as conn:
        return _to_response(_load_request(conn, request_id))


@app.post("/v1/approval-requests/{request_id}/decide", dependencies=[Depends(require_api_key)])
def decide_approval_request(request_id: str, body: DecideRequest):
    """A human approves or denies. Decisions are immutable."""
    with connect() as conn:
        row = _load_request(conn, request_id)

        if row["status"] in TERMINAL_STATES:
            raise HTTPException(
                status_code=409,
                detail=f"request {request_id} was already decided ({row['status']}); decisions are immutable",
            )
        if row["status"] == "expired":
            raise HTTPException(
                status_code=410,
                detail=f"request {request_id} expired at {row['expires_at']} without a decision",
            )

        comment = (body.comment or "").strip()
        if body.decision == "deny" and not comment:
            raise HTTPException(status_code=422, detail="a denial requires a comment explaining why")

        approver = body.approver.model_dump()
        if approver["role"] != row["required_role"]:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"policy {row['policy_id']} requires role {row['required_role']!r}; "
                    f"{approver['name']} holds {approver['role']!r}"
                ),
            )

        decided_at = to_iso(utcnow())
        status = "approved" if body.decision == "approve" else "denied"
        action = json.loads(row["action_json"])
        evidence = json.loads(row["evidence_json"])
        agent = json.loads(row["agent_json"])

        record = audit.build_and_append(
            conn,
            approval_request_id=request_id,
            decision=status,
            decided_by=approver,
            comment=comment or None,
            policy=_policy_reference(row),
            action=action,
            evidence=evidence,
            agent=agent,
            submitted_at=row["submitted_at"],
            decided_at=decided_at,
        )

        decision = {
            "decision": body.decision,
            "decided_by": approver,
            "comment": comment or None,
            "decided_at": decided_at,
        }
        conn.execute(
            "UPDATE approval_requests SET status = ?, decision_json = ?, audit_record_id = ? WHERE id = ?",
            (status, json.dumps(decision), record["audit_record_id"], request_id),
        )
        return _to_response(
            conn.execute("SELECT * FROM approval_requests WHERE id = ?", (request_id,)).fetchone()
        )


@app.get("/v1/audit-records/{audit_record_id}", dependencies=[Depends(require_api_key)])
def get_audit_record(
    audit_record_id: str,
    request: Request,
    fmt: str | None = Query(default=None, alias="format"),
):
    """The signed proof. JSON by default; `?format=html` renders the examiner view."""
    with connect() as conn:
        row = audit.fetch(conn, audit_record_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"no audit record {audit_record_id}")

        record, signature_check, chain_check = audit.verify_stored(conn, row)
        wants_html = fmt == "html" or (
            fmt is None and "text/html" in request.headers.get("accept", "")
        )
        if not wants_html:
            return record

        position, total = audit.chain_position(conn, row["seq"])
        return templates.TemplateResponse(
            request=request,
            name="audit.html",
            context={
                "record": record,
                "record_json": json.dumps(record, indent=2),
                "signature_check": signature_check,
                "chain_check": chain_check,
                "position": position,
                "total": total,
                "public_key": public_key_b64(),
                "key_id": config.KEY_ID,
            },
        )


# ── approver web view support ────────────────────────────────────────────────


@app.get("/ui/queue", dependencies=[Depends(require_api_key)])
def ui_queue():
    """Pending queue plus recent decisions, for the browser page. Not part of the
    specified API surface — the agent-facing contract is the four /v1 endpoints."""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM approval_requests ORDER BY submitted_at DESC").fetchall()
        rows = [_apply_expiry(conn, row) for row in rows]

        pending, recent = [], []
        for row in rows:
            action = json.loads(row["action_json"])
            entry = {
                "id": row["id"],
                "status": row["status"],
                "summary": action["summary"],
                "action_type": action["type"],
                "required_role": row["required_role"],
                "policy_id": row["policy_id"],
                "submitted_at": row["submitted_at"],
                "expires_at": row["expires_at"],
                "audit_record_id": row["audit_record_id"],
            }
            (pending if row["status"] == "pending" else recent).append(entry)

        return {"pending": pending, "recent": recent[:10]}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(config.STATIC_DIR / "index.html")


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok", "policies": len(POLICIES)}
