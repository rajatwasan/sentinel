// Approver view. Vanilla JS, no build step, no framework.
// Identity is asserted, not authenticated — see spec.md §Conventions. Demo only.

const APPROVERS = [
  { user_id: "usr_maya",  name: "Maya Ortiz",  role: "compliance_officer" },
  { user_id: "usr_sam",   name: "Sam Reyes",   role: "finance_admin" },
  { user_id: "usr_priya", name: "Priya Nair",  role: "chief_compliance_officer" },
];

let selectedId = null;
let lastError = null;

const $ = (id) => document.getElementById(id);
const apiKey = () => $("apikey").value.trim();

function currentApprover() {
  return APPROVERS[$("approver").selectedIndex] || APPROVERS[0];
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${apiKey()}`,
      ...(options.headers || {}),
    },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw { status: response.status, detail: body.detail || response.statusText };
  }
  return body;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
  );
}

function shortTime(iso) {
  if (!iso) return "—";
  return iso.replace("T", " ").replace("Z", " UTC");
}

// ── queue ────────────────────────────────────────────────────────────────────

function renderQueueItem(item) {
  const selected = item.id === selectedId ? " selected" : "";
  return `
    <li class="${selected}" data-id="${item.id}">
      <div class="summary">${escapeHtml(item.summary)}</div>
      <div class="meta">
        <span class="badge ${item.status}">${item.status.replace("_", " ")}</span>
        ${item.required_role ? " · " + escapeHtml(item.required_role) : ""}
      </div>
    </li>`;
}

async function refreshQueue() {
  let data;
  try {
    data = await api("/ui/queue");
  } catch (error) {
    $("pending-list").innerHTML =
      `<li class="meta">Cannot reach the API (${escapeHtml(error.detail)}). Check the API key.</li>`;
    return;
  }

  $("pending-count").textContent = data.pending.length;
  $("pending-list").innerHTML =
    data.pending.map(renderQueueItem).join("") ||
    `<li class="meta">Queue is empty.</li>`;
  $("recent-list").innerHTML =
    data.recent.map(renderQueueItem).join("") ||
    `<li class="meta">Nothing decided yet.</li>`;

  document.querySelectorAll(".queue li[data-id]").forEach((element) => {
    element.onclick = () => select(element.dataset.id);
  });
}

// ── detail ───────────────────────────────────────────────────────────────────

function evidenceHtml(evidence) {
  if (!evidence.length) return `<p class="meta">No evidence attached.</p>`;
  return `<ul class="evidence">${evidence
    .map(
      (item) => `
    <li>
      <div class="type">${escapeHtml(item.type.replace(/_/g, " "))}</div>
      ${item.note ? `<div class="note">${escapeHtml(item.note)}</div>` : ""}
      <div class="hash">${escapeHtml(item.uri)}</div>
      <div class="hash">sha256 ${escapeHtml(item.sha256)}</div>
    </li>`
    )
    .join("")}</ul>`;
}

function paramsHtml(params) {
  return Object.entries(params)
    .map(
      ([key, value]) =>
        `<tr><td>${escapeHtml(key)}</td><td class="mono">${escapeHtml(
          typeof value === "number" ? value.toLocaleString("en-US") : value
        )}</td></tr>`
    )
    .join("");
}

function decisionHtml(request) {
  const decision = request.decision;
  const auditHref = `/v1/audit-records/${request.audit_record_id}?format=html&key=${encodeURIComponent(apiKey())}`;

  if (!decision) {
    return `
      <div class="card">
        <h3>Outcome</h3>
        <p><span class="badge ${request.status}">${request.status.replace("_", " ")}</span></p>
        ${
          request.audit_record_id
            ? `<a class="audit-link" href="${auditHref}" target="_blank">Open audit record →</a>`
            : ""
        }
      </div>`;
  }

  return `
    <div class="card">
      <h3>Decision</h3>
      <table class="kv">
        <tr><td>Outcome</td><td><span class="badge ${request.status}">${request.status}</span></td></tr>
        <tr><td>Decided by</td><td>${escapeHtml(decision.decided_by.name)} · ${escapeHtml(decision.decided_by.role)}</td></tr>
        <tr><td>Reason</td><td>${escapeHtml(decision.comment || "—")}</td></tr>
        <tr><td>Decided at</td><td class="mono">${shortTime(decision.decided_at)}</td></tr>
      </table>
      <a class="audit-link" href="${auditHref}" target="_blank">Open audit record →</a>
    </div>`;
}

function decideFormHtml() {
  const approver = currentApprover();
  return `
    <div class="card decide">
      <h3>Your decision</h3>
      <textarea id="comment" placeholder="Reason — required to deny, recorded either way."></textarea>
      <div class="buttons">
        <button class="approve" id="btn-approve">Approve as ${escapeHtml(approver.name)}</button>
        <button class="deny" id="btn-deny">Deny</button>
      </div>
      ${
        lastError
          ? `<div class="error"><span class="code">${lastError.status}</span>${escapeHtml(lastError.detail)}</div>`
          : ""
      }
    </div>`;
}

async function renderDetail(request) {
  const action = request.action;
  const pending = request.status === "pending";

  $("detail").innerHTML = `
    <h2>${escapeHtml(action.summary)}</h2>
    <div class="subhead">${escapeHtml(request.id)} · ${escapeHtml(action.type)}</div>

    ${
      request.policy
        ? `<div class="policy-note">
             Policy <strong>${escapeHtml(request.policy.policy_id)}</strong> v${request.policy.version}
             requires approval from <strong>${escapeHtml(request.required_role)}</strong>.
           </div>`
        : `<div class="policy-note">No policy matched. No human approval was required.</div>`
    }

    <div class="card">
      <h3>Proposed action</h3>
      <table class="kv">${paramsHtml(action.params)}</table>
    </div>

    <div class="card">
      <h3>Evidence the agent gathered</h3>
      ${evidenceHtml(request.evidence)}
    </div>

    <div class="card">
      <h3>Provenance</h3>
      <table class="kv">
        <tr><td>Agent</td><td class="mono">${escapeHtml(request.agent.agent_id)} v${escapeHtml(request.agent.agent_version)}</td></tr>
        <tr><td>Model</td><td class="mono">${escapeHtml(request.agent.model)}</td></tr>
        <tr><td>Submitted</td><td class="mono">${shortTime(request.submitted_at)}</td></tr>
        <tr><td>Expires</td><td class="mono">${shortTime(request.expires_at)}</td></tr>
      </table>
    </div>

    ${pending ? decideFormHtml() : decisionHtml(request)}
  `;

  if (pending) {
    $("btn-approve").onclick = () => decide(request.id, "approve");
    $("btn-deny").onclick = () => decide(request.id, "deny");
  }
}

async function select(id) {
  selectedId = id;
  lastError = null;
  try {
    await renderDetail(await api(`/v1/approval-requests/${id}`));
  } catch (error) {
    $("detail").innerHTML = `<div class="error"><span class="code">${error.status}</span>${escapeHtml(error.detail)}</div>`;
  }
  await refreshQueue();
}

async function decide(id, decision) {
  const comment = $("comment").value.trim();
  const buttons = document.querySelectorAll(".decide button");
  buttons.forEach((button) => (button.disabled = true));
  lastError = null;

  try {
    await api(`/v1/approval-requests/${id}/decide`, {
      method: "POST",
      body: JSON.stringify({ decision, approver: currentApprover(), comment }),
    });
  } catch (error) {
    lastError = error;
  }

  await select(id);
}

// ── boot ─────────────────────────────────────────────────────────────────────

$("approver").innerHTML = APPROVERS.map(
  (approver) => `<option>${approver.name} · ${approver.role}</option>`
).join("");
$("approver").onchange = () => selectedId && select(selectedId);

refreshQueue();
setInterval(() => {
  refreshQueue();
  // Keep an open request in sync if it is decided elsewhere (e.g. via curl).
  if (selectedId && !document.querySelector(".decide")) select(selectedId);
}, 2000);
