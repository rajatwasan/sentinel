# Sentinel — Human-in-the-Loop Approval API

**Demo spec.** An AI agent proposes a financial action. A declarative policy decides whether a human must sign off, and which role. A human approves or denies. Sentinel emits a signed audit record that answers, on its face: who authorized, under what policy, on what evidence, at what time, with what agent and model.

## The 60-second story

1. An onboarding agent finishes KYC/AML for a new accredited investor and prepares the subscription package. Regulation requires a human to authorize before execution, so the agent does not execute — it submits the action to Sentinel.
2. Sentinel matches the action against policy: subscriptions of $100k or more require a `compliance_officer`. Status: `pending`.
3. A compliance officer reviews the action and its evidence, then approves.
4. Sentinel writes a signed, hash-chained audit record. The agent polls, sees `approved`, and executes. The record is the proof.

Four endpoints. Nothing else.

| Endpoint | Purpose |
|---|---|
| `POST /approval-requests` | Agent submits a proposed action |
| `GET /approval-requests/:id` | Anyone checks state (agents poll this) |
| `POST /approval-requests/:id/decide` | Human approves or denies |
| `GET /audit-records/:id` | Fetch the signed proof |

## Conventions

- Base URL: `http://localhost:8080/v1`. JSON in, JSON out.
- Auth: one static API key, `Authorization: Bearer $SENTINEL_API_KEY`. Approver identity is asserted in the request body, not authenticated. Demo-only; stated plainly, not hidden.
- Timestamps are UTC ISO 8601. IDs are prefixed (`apr_`, `aud_`, `pol-`).
- SHA-256 values are truncated to 12 hex chars in examples for legibility. Real payloads carry full 64-char digests.
- All names, people, funds, firms, and hashes in examples are fictional.

## Request lifecycle

```
pending ──▶ approved
   │  └───▶ denied
   └──────▶ expired        (policy timeout elapsed, no decision)

auto_approved              (terminal at creation: no policy matched)
```

Decisions are immutable. There is no re-decide.

---

## 1. Endpoints

### POST /approval-requests

The agent submits the action it wants to take, with the evidence it gathered. It never executes first.

Request:

```json
{
  "agent": {
    "agent_id": "onboarding-agent",
    "agent_version": "0.3.1",
    "model": "claude-sonnet-5"
  },
  "action": {
    "type": "investor.subscription.execute",
    "summary": "Execute $250,000 subscription for Dana Whitfield into Meridian Growth Fund I, L.P.",
    "params": {
      "investor_id": "inv_8214",
      "fund_id": "fund_meridian_1",
      "amount_usd": 250000
    }
  },
  "evidence": [
    {
      "type": "kyc_report",
      "uri": "file://evidence/kyc_inv_8214.pdf",
      "sha256": "9f86d0818846",
      "note": "Identity verified 2026-07-28."
    },
    {
      "type": "aml_screening",
      "uri": "file://evidence/aml_inv_8214.json",
      "sha256": "60303ae22b99",
      "note": "Sanctions and PEP screen: no hits."
    },
    {
      "type": "accreditation_verification",
      "uri": "file://evidence/accred_inv_8214.pdf",
      "sha256": "fd61a03af4f7",
      "note": "Third-party accredited-investor letter, dated 2026-07-14."
    },
    {
      "type": "subscription_agreement",
      "uri": "file://evidence/sub_agreement_inv_8214.pdf",
      "sha256": "a4e624d686e0",
      "note": "Unsigned package prepared by agent."
    }
  ]
}
```

Response `201`:

```json
{
  "id": "apr_7f3k9q",
  "status": "pending",
  "policy": { "policy_id": "pol-subscription-100k", "version": 1 },
  "required_role": "compliance_officer",
  "submitted_at": "2026-07-28T14:05:07Z",
  "expires_at": "2026-07-29T14:05:07Z"
}
```

If no policy matches, the response is `status: "auto_approved"` with `policy: null` and an `audit_record_id` — the non-decision is audited too.

### GET /approval-requests/:id

The reviewer reads this before deciding. The agent polls it after submitting. Returns everything submitted, plus current state:

```json
{
  "id": "apr_7f3k9q",
  "status": "approved",
  "policy": { "policy_id": "pol-subscription-100k", "version": 1 },
  "required_role": "compliance_officer",
  "agent": { "agent_id": "onboarding-agent", "agent_version": "0.3.1", "model": "claude-sonnet-5" },
  "action": { "type": "investor.subscription.execute", "summary": "Execute $250,000 subscription for Dana Whitfield into Meridian Growth Fund I, L.P.", "params": { "investor_id": "inv_8214", "fund_id": "fund_meridian_1", "amount_usd": 250000 } },
  "evidence": [ "…as submitted…" ],
  "decision": {
    "decision": "approve",
    "decided_by": { "user_id": "usr_maya", "name": "Maya Ortiz", "role": "compliance_officer" },
    "comment": "Reviewed KYC, AML screen, and accreditation letter. Approved.",
    "decided_at": "2026-07-28T14:11:32Z"
  },
  "audit_record_id": "aud_m2x8p4",
  "submitted_at": "2026-07-28T14:05:07Z",
  "expires_at": "2026-07-29T14:05:07Z"
}
```

`decision` and `audit_record_id` are `null` while pending.

### POST /approval-requests/:id/decide

Request (approve):

```json
{
  "decision": "approve",
  "approver": { "user_id": "usr_maya", "name": "Maya Ortiz", "role": "compliance_officer" },
  "comment": "Reviewed KYC, AML screen, and accreditation letter. Approved."
}
```

Request (deny — `comment` is mandatory on denial):

```json
{
  "decision": "deny",
  "approver": { "user_id": "usr_maya", "name": "Maya Ortiz", "role": "compliance_officer" },
  "comment": "Accreditation letter is addressed to a different entity than the subscribing LLC. Resubmit with corrected documentation."
}
```

Response `200`: the full approval request (as in the GET above) with `status` updated and `audit_record_id` set.

Errors:

| Code | Meaning |
|---|---|
| `403` | Approver's role does not match the policy's required role |
| `409` | Already decided — decisions are immutable |
| `410` | Request expired before a decision |
| `422` | Denial without a comment |

### GET /audit-records/:id

Returns the signed record. See §3.

---

## 2. Policy schema

Policies are declarative JSON, loaded from `policies.json` at startup. Evaluation is top-down, first match wins. No match → auto-approve, audited. The demo engine supports exactly one condition and `approvals: 1`; the shape scales to compound conditions and quorums without changing the schema.

```json
{
  "policy_id": "string",
  "version": 1,
  "description": "one sentence, human-readable",
  "action_type": "which action.type this applies to",
  "when": { "field": "params.<path>", "op": ">= | > | == | <", "value": 0 },
  "require": { "role": "string", "approvals": 1 },
  "timeout": { "after_hours": 24, "then": "expire" }
}
```

`"when": null` means the policy always applies to that action type. This is the whole grammar: **actions of type X, above threshold Y, require approval from role Z.**

Three worked policies:

```json
[
  {
    "policy_id": "pol-subscription-100k",
    "version": 1,
    "description": "Subscription executions of $100,000 or more require a compliance officer.",
    "action_type": "investor.subscription.execute",
    "when": { "field": "params.amount_usd", "op": ">=", "value": 100000 },
    "require": { "role": "compliance_officer", "approvals": 1 },
    "timeout": { "after_hours": 24, "then": "expire" }
  },
  {
    "policy_id": "pol-wire-any",
    "version": 1,
    "description": "Any outbound wire requires a finance admin, regardless of amount.",
    "action_type": "funds.wire.initiate",
    "when": null,
    "require": { "role": "finance_admin", "approvals": 1 },
    "timeout": { "after_hours": 4, "then": "expire" }
  },
  {
    "policy_id": "pol-kyc-override-cco",
    "version": 1,
    "description": "Overriding a failed or stale KYC check requires the chief compliance officer.",
    "action_type": "investor.kyc.override",
    "when": null,
    "require": { "role": "chief_compliance_officer", "approvals": 1 },
    "timeout": { "after_hours": 24, "then": "expire" }
  }
]
```

---

## 3. Audit record

The record must answer five questions without opening anything else:

| Question | Field |
|---|---|
| Who authorized? | `decided_by` |
| Under what policy? | `policy` (id + version) |
| On what evidence? | `evidence` (types + content hashes) |
| At what time? | `submitted_at`, `decided_at` |
| What agent and model proposed it? | `agent` |

```json
{
  "audit_record_id": "aud_m2x8p4",
  "approval_request_id": "apr_7f3k9q",
  "decision": "approved",
  "decided_by": { "user_id": "usr_maya", "name": "Maya Ortiz", "role": "compliance_officer" },
  "comment": "Reviewed KYC, AML screen, and accreditation letter. Approved.",
  "policy": { "policy_id": "pol-subscription-100k", "version": 1 },
  "action": {
    "type": "investor.subscription.execute",
    "summary": "Execute $250,000 subscription for Dana Whitfield into Meridian Growth Fund I, L.P.",
    "params": { "investor_id": "inv_8214", "fund_id": "fund_meridian_1", "amount_usd": 250000 }
  },
  "evidence": [
    { "type": "kyc_report", "sha256": "9f86d0818846" },
    { "type": "aml_screening", "sha256": "60303ae22b99" },
    { "type": "accreditation_verification", "sha256": "fd61a03af4f7" },
    { "type": "subscription_agreement", "sha256": "a4e624d686e0" }
  ],
  "agent": { "agent_id": "onboarding-agent", "agent_version": "0.3.1", "model": "claude-sonnet-5" },
  "submitted_at": "2026-07-28T14:05:07Z",
  "decided_at": "2026-07-28T14:11:32Z",
  "prev_record_sha256": "3c9dc9f8e6a1",
  "signature": {
    "alg": "Ed25519",
    "key_id": "sentinel-demo-key-1",
    "signed_sha256": "ab12f409cc37",
    "value": "base64(ed25519_signature)"
  }
}
```

**Signing.** Serialize the record minus `signature` with canonical JSON (RFC 8785 JCS), hash with SHA-256, sign the hash with the server's Ed25519 key. `signed_sha256` is that hash; `value` is the signature. One keypair for the demo; the public key is printed at server startup and committed to this repo. Records are hash-chained: `prev_record_sha256` is the signed hash of the previous record (genesis: `null`). Edit any record and every record after it breaks. Verification is offline: canonical-serialize, hash, check the signature against the public key — no API call needed.

Auto-approved and denied actions get records too. A denied record carries `decision: "denied"` and the mandatory comment. Auto-approved carries `decided_by: null` and `policy: null` — the record shows no human was required, and by whose rules.

---

## 4. Sequence diagrams

### Happy path — approval

```mermaid
sequenceDiagram
    participant A as Agent
    participant S as Sentinel API
    participant H as Compliance officer
    A->>S: POST /approval-requests (action + evidence)
    S->>S: Match pol-subscription-100k
    S-->>A: 201 pending, required_role: compliance_officer
    H->>S: GET /approval-requests/apr_7f3k9q
    S-->>H: action, evidence hashes, policy
    H->>S: POST /approval-requests/apr_7f3k9q/decide (approve)
    S->>S: Check role, write + sign audit record
    S-->>H: 200 approved, audit_record_id: aud_m2x8p4
    A->>S: GET /approval-requests/apr_7f3k9q (poll)
    S-->>A: approved
    Note over A: Agent executes the subscription
    A->>S: GET /audit-records/aud_m2x8p4
    S-->>A: signed record
```

### Denial path

```mermaid
sequenceDiagram
    participant A as Agent
    participant S as Sentinel API
    participant H as Compliance officer
    A->>S: POST /approval-requests (action + evidence)
    S-->>A: 201 pending
    H->>S: GET /approval-requests/apr_9k2wvt
    S-->>H: action, evidence hashes, policy
    H->>S: POST /approval-requests/apr_9k2wvt/decide (deny + reason)
    S->>S: Write + sign audit record
    S-->>H: 200 denied
    A->>S: GET /approval-requests/apr_9k2wvt (poll)
    S-->>A: denied, reason attached
    Note over A: Agent stops. The action is never executed.
```

---

## Demo script

```bash
export SENTINEL_API_KEY=demo
# 1. Agent proposes
curl -s -X POST localhost:8080/v1/approval-requests \
  -H "Authorization: Bearer $SENTINEL_API_KEY" -d @subscription.json
# 2. Human reads
curl -s localhost:8080/v1/approval-requests/apr_7f3k9q \
  -H "Authorization: Bearer $SENTINEL_API_KEY"
# 3. Human decides
curl -s -X POST localhost:8080/v1/approval-requests/apr_7f3k9q/decide \
  -H "Authorization: Bearer $SENTINEL_API_KEY" -d @approve.json
# 4. Anyone verifies
curl -s localhost:8080/v1/audit-records/aud_m2x8p4 \
  -H "Authorization: Bearer $SENTINEL_API_KEY"
```

## Build notes

One process, one SQLite file, `policies.json` on disk, Ed25519 from the standard crypto library. No queues, no webhooks (agents poll), no policy admin API, no user management, no multi-approver quorum. One person, one weekend.

## Not verified — flagged, not filled

- **Regulatory citation.** The brief states regulation requires human authorization before executing the subscription. This spec takes that as given and cites no specific rule. Confirm the exact requirement with counsel before putting a rule number on any slide.
- **Vendor integrations.** No KYC/AML provider integration exists. Evidence enters by reference and content hash; the design is provider-agnostic.
- **Example data.** Every person, fund, firm, ID, and hash above is fictional and illustrative. This document specifies a demo; it does not claim a built or shipped product.
