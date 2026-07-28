# Sentinel

Human-in-the-loop approval for AI agents taking financial actions.

An agent proposes an action. A declarative policy decides whether a human must sign off, and which role. A human approves or denies. Sentinel emits a signed, append-only audit record that answers, on its face: **who authorized, under what policy, on what evidence, at what time, with what agent and model.**

The demo case: an onboarding agent has run KYC/AML for an accredited investor and prepared a $250,000 subscription package. Regulation requires a human to authorize before execution. The agent does not execute — it submits and blocks.

Built to the design in [`spec.md`](spec.md).

---

## Run it

```bash
docker compose up
```

That is the whole setup. It builds the image, seeds the scenario, generates the Ed25519 signing key, and serves on **http://localhost:8080**. No external services, no accounts, no API keys to obtain. The one API key is the literal string `demo`.

<details>
<summary>Running without Docker</summary>

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/seed.py
uvicorn app.main:app --port 8080
```

Then drop the `docker compose exec api` prefix from every command below.
</details>

---

## The 60-second demo

Two terminals and a browser. Left terminal runs the agent, browser is the approver, right terminal is for the examiner.

### 0:00 — Start, and show the queue is empty

```bash
docker compose up
```

Open **http://localhost:8080**.

> "This is a compliance officer's queue. Nothing in it. On the other side there's an AI agent onboarding an investor."

### 0:10 — The agent proposes an action, and blocks

```bash
docker compose exec api python scripts/mock_agent.py
```

> "The agent has finished KYC and AML. It's prepared a $250,000 subscription. It is *not* going to execute it — regulation requires a human. So it submits the action and stops."

The terminal prints the request ID, the policy that matched, and `Blocked on human decision`. It sits there waiting.

> "Note what it says: policy `pol-subscription-100k`, requires a compliance officer. Nobody wrote that in code — it's a line of YAML."

### 0:25 — The human reviews and approves

Refresh the browser. The request is in the queue. Click it.

> "Here's what the human sees. The action, the amount, and every piece of evidence the agent gathered — KYC, the AML screen, the accreditation letter — each with a SHA-256 of the document's contents. And which agent and model proposed it."

Type a reason, click **Approve**.

### 0:40 — The agent unblocks and executes

Point at the left terminal.

> "The agent was waiting on that click. It's now authorized, and only now does it execute."

It prints `APPROVED by Maya Ortiz`, then `▶ Executing subscription`.

### 0:50 — The audit record

Click **Open audit record →** in the browser.

> "This is the artifact an examiner asks for. Who authorized it, under which policy version, against which documents by content hash, at what time, and which agent and model proposed it. Signed with Ed25519, and chained to the record before it — change any record and every record after it stops verifying."

**Total: 60 seconds.** Stop here unless asked for more.

---

## The denial path

```bash
docker compose exec api python scripts/mock_agent.py --scenario mismatch
```

A $500,000 subscription where the accreditation letter is issued to *Vale Holdings LLC* but the subscriber is the *Corbin Vale Family Trust*. The agent surfaces the facts without editorializing; the mismatch is visible in the evidence notes.

Deny it, with a reason. The agent prints `DENIED`, `■ Not executing`, and exits non-zero. A denial is a first-class audit record, not a missing approval.

---

## It does not just work on the happy path

Every one of these is a real code path, not a stub:

```bash
K="Authorization: Bearer demo"
ID=<a pending request id>

# 403 — wrong role. Switch the identity dropdown to Sam Reyes (finance_admin) and try to approve.
curl -s -X POST localhost:8080/v1/approval-requests/$ID/decide -H "$K" -H 'Content-Type: application/json' \
  -d '{"decision":"approve","approver":{"user_id":"usr_sam","name":"Sam Reyes","role":"finance_admin"},"comment":"ok"}'

# 422 — a denial with no reason is refused.
curl -s -X POST localhost:8080/v1/approval-requests/$ID/decide -H "$K" -H 'Content-Type: application/json' \
  -d '{"decision":"deny","approver":{"user_id":"usr_maya","name":"Maya Ortiz","role":"compliance_officer"},"comment":""}'

# 409 — decisions are immutable. Decide the same request twice.
# 401 — wrong API key.
```

**Below the threshold, no human is asked — and that is recorded too.** A $99,999 subscription does not match `pol-subscription-100k`:

```bash
curl -s -X POST localhost:8080/v1/approval-requests -H "$K" -H 'Content-Type: application/json' -d '{
  "agent":{"agent_id":"onboarding-agent","agent_version":"0.3.1","model":"claude-sonnet-5"},
  "action":{"type":"investor.subscription.execute","summary":"Execute $99,999 subscription",
            "params":{"investor_id":"inv_1","fund_id":"fund_meridian_1","amount_usd":99999}},
  "evidence":[]}'
```

Returns `auto_approved` with an audit record. "Nobody approved this" is a recorded fact, not an absence of one.

---

## Prove the audit log is worth something

```bash
# Verify one record against the public key on disk — the server does not vouch for itself.
docker compose exec api python scripts/verify_audit.py <audit_record_id>

# Verify every record and every chain link.
docker compose exec api python scripts/verify_audit.py --chain

# Try to edit the audit log. SQLite triggers refuse.
docker compose exec api python -c "
from app.db import connect
with connect() as c: c.execute(\"UPDATE audit_records SET record_json='{}'\")"
# -> sqlite3.IntegrityError: audit_records is append-only: updates are refused

# Canonicalization, policy evaluation, and tamper detection, offline:
docker compose exec api python scripts/selftest.py
```

`selftest.py` checks the canonicalizer against the **RFC 8785 test vectors**, not against itself. A signature is only worth something if an independent verifier serializes the record to the same bytes.

---

## API

Four endpoints, exactly as specified. Base `http://localhost:8080/v1`, auth `Authorization: Bearer demo`.

| Endpoint | Purpose |
|---|---|
| `POST /approval-requests` | Agent submits a proposed action |
| `GET /approval-requests/:id` | Read state; agents poll this |
| `POST /approval-requests/:id/decide` | Human approves or denies |
| `GET /audit-records/:id` | Signed proof — JSON, or `?format=html` for the examiner view |

Lifecycle:

```
pending ──▶ approved
   │  └───▶ denied
   └──────▶ expired          (policy timeout elapsed, no decision)

auto_approved                (terminal at creation: no policy matched)
```

`GET /ui/queue` backs the browser page. It sits outside `/v1` deliberately, so the agent-facing contract stays exactly four endpoints.

## Policy

`policies.yaml`, top-down, first match wins. The whole grammar is: **actions of type X, above threshold Y, require approval from role Z.**

```yaml
- policy_id: pol-subscription-100k
  version: 1
  description: Subscription executions of $100,000 or more require a compliance officer.
  action_type: investor.subscription.execute
  when: { field: params.amount_usd, op: ">=", value: 100000 }
  require: { role: compliance_officer, approvals: 1 }
  timeout: { after_hours: 24, then: expire }
```

Three policies ship: the one above, any outbound wire → `finance_admin`, and a KYC override → `chief_compliance_officer`. Edit the file, restart, done. A malformed policy fails at startup rather than at decision time.

## Audit record

```
record (minus signature) ──▶ RFC 8785 canonical JSON ──▶ SHA-256 ──▶ Ed25519 signature
```

Each record carries `prev_record_sha256`, the signed digest of the record before it. The chain is inside the signature, so a rewritten history breaks visibly. The public key is printed at startup and written to `data/public_key.txt`; verification is offline.

Append-only is enforced by SQLite triggers, not by convention.

## Layout

```
app/
  main.py       the four endpoints, plus the queue feed and examiner view
  policy.py     YAML policy evaluator
  canonical.py  RFC 8785 canonical JSON
  signing.py    Ed25519 sign / verify, key management
  audit.py      record construction, append, chain verification
  db.py         SQLite schema and append-only triggers
scripts/
  seed.py         writes the evidence documents and hashes them
  mock_agent.py   submits an action and blocks on the decision
  verify_audit.py offline verifier
  selftest.py     RFC 8785 vectors, policy boundaries, tamper detection
static/         approver view (vanilla HTML/JS, no build step)
templates/      examiner-facing audit record page
policies.yaml   the policy
```

Runtime state lives in `data/` — SQLite database, signing key, seeded evidence. Delete the directory to start clean.

## Deliberately not built

No LangGraph, no memory layer, no multi-agent orchestration. No auth beyond the static key — **approver identity is asserted in the request body, not authenticated**, which is fine for a demo and nowhere near production. No webhooks (agents poll), no policy admin API, no user management, no multi-approver quorum. The policy schema has room for quorums; the evaluator refuses `approvals > 1` at load time rather than pretending.

Expiry is evaluated on read and flips a request to `expired`; it does not write an audit record. `spec.md` is silent on that, so it is not built rather than invented.

## Verified

`scripts/selftest.py` passes 15 checks: both RFC 8785 canonicalization vectors, policy threshold boundaries at $99,999 / $100,000 / $250,000, and four tamper-detection cases. The full demo — submit, block, approve, execute, deny, verify chain — has been run end to end, along with the 401/403/404/409/410/422 paths, expiry, auto-approve, and the append-only triggers.

Building the container image needs one-time network access to fetch the Python base image and the Python packages in `requirements.txt`. After that, everything runs offline.

Every person, fund, firm, identifier, and document in this repo is fictional. This is a demo, not a shipped product.
