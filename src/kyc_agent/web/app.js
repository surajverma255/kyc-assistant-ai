"use strict";
// No frameworks, no build step, no inline scripts (so a strict Content-Security-Policy works).
// SECURITY: every value that came from the server or a user goes through esc() before it is
// placed in HTML, because case text and reviewer notes are attacker-controlled strings.

const $ = (sel, el = document) => el.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const app = { token: null, user: null, role: null, samples: [] };

const STATUS = {
  auto_approved: ["Auto-approved", "ok"],
  needs_review: ["Needs analyst review", "warn"],
  needs_edd: ["Enhanced review required", "warn"],
  pending_review: ["Awaiting human review", "warn"],
  escalated_compliance: ["Escalated to compliance", "bad"],
  rejected: ["Rejected by rule", "bad"],
  approved_by_reviewer: ["Approved by reviewer", "ok"],
  rejected_by_reviewer: ["Rejected by reviewer", "bad"],
  awaiting_customer_info: ["Awaiting customer info", "info"],
  error: ["Processing error", "bad"],
};
const badge = (status) => {
  const [label, tone] = STATUS[status] || [status, "info"];
  return `<span class="badge b-${tone}">${esc(label)}</span>`;
};

function showMsg(text, ok = false) {
  const el = $("#msg");
  el.textContent = text;
  el.className = "msg" + (ok ? " ok" : "");
  el.hidden = !text;
}

function errorText(body, status) {
  const d = body && body.detail;
  if (Array.isArray(d)) return d.map((e) => `${(e.loc || []).slice(1).join(".")}: ${e.msg}`).join("; ");
  if (typeof d === "string") return d;
  return `Request failed (${status})`;
}

async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  if (app.token) headers.Authorization = "Bearer " + app.token;
  const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    if (res.status === 401 && app.token) {   // expired (30 min) or the server restarted
      app.token = null; app.user = null; app.role = null;
      $("#whoami").textContent = "Not signed in";
      document.querySelectorAll("#personas button").forEach((b) => b.setAttribute("aria-pressed", "false"));
      const err = new Error("Your demo session expired. Click a role at the top right to sign in again.");
      err.status = 401;
      throw err;
    }
    const err = new Error(errorText(data, res.status));
    err.status = res.status;
    throw err;
  }
  return data;
}

// ---------------------------------------------------------------- rendering

function kv(rows) {
  return "<table>" + rows.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v ?? "—")}</td></tr>`).join("") + "</table>";
}

function renderCase(d) {
  const parts = [];
  parts.push(`<div class="card"><h2>${esc(d.case_id)} ${badge(d.status)}</h2>` +
    (d.review_type ? `<p class="hint">Review type: <b>${esc(d.review_type)}</b></p>` : "") + "</div>");

  if (d.summary) {
    const src = { llm: ["Written by the LLM, checked by a guardrail", "info"],
      fallback: ["Template (LLM unavailable)", "warn"],
      fallback_guard: ["Template (LLM text blocked by guardrail)", "warn"] }[d.summary_source] || [d.summary_source, "info"];
    parts.push(`<div class="card"><h2>Summary <span class="badge b-${src[1]}">${esc(src[0])}</span></h2>
      <p><b>${esc(d.summary.headline)}</b></p>
      <ul>${(d.summary.key_points || []).map((p) => `<li>${esc(p)}</li>`).join("")}</ul>
      ${(d.summary.suggested_checks || []).length ? "<h3>Suggested checks</h3><ul>" +
        d.summary.suggested_checks.map((p) => `<li>${esc(p)}</li>`).join("") + "</ul>" : ""}
      <p class="hint">Advisory only. The routing above was decided by code, not by the model.</p></div>`);
  }

  if (d.risk) {
    const tone = d.risk.rating === "high" ? "bad" : d.risk.rating === "medium" ? "warn" : "ok";
    parts.push(`<div class="card"><h2>Risk <span class="badge b-${tone}">${esc(d.risk.rating)} · ${esc(d.risk.score)}/100</span>
      ${d.risk.edd_required ? '<span class="badge b-bad">enhanced review forced</span>' : ""}</h2>
      <div class="bar"><i class="fill-${tone}" data-width="${Math.min(100, Number(d.risk.score) || 0)}"></i></div>
      ${d.risk.factors.length ? "<table>" + d.risk.factors.map((f) =>
        `<tr><th>${esc(f.name)} (+${esc(f.points)})</th><td>${esc(f.detail)}</td></tr>`).join("") + "</table>"
        : '<p class="hint">No risk factors.</p>'}</div>`);
  }

  const findings = (d.findings || []).map((f) =>
    `<tr><th>${esc(f.code)}</th><td><span class="badge b-${f.severity === "hard_fail" ? "bad" : "warn"}">${esc(f.severity)}</span> ${esc(f.message)}</td></tr>`);
  const hits = (d.hits || []).map((h) =>
    `<tr><th>${esc(h.entry_id)} · ${esc(h.list_source)}</th><td><span class="badge b-${h.strength === "confirmed_candidate" ? "bad" : h.strength === "potential" ? "warn" : "info"}">${esc(h.strength)}</span>
     name similarity ${esc(h.score)}%, date of birth match: ${esc(h.dob_match ?? "unknown")}. ${esc(h.reason || "")}</td></tr>`);
  parts.push(`<div class="card"><h2>Rule checks and screening</h2>
    ${(d.missing_fields || []).length ? `<p>Missing fields: <b>${esc(d.missing_fields.join(", "))}</b></p>` : ""}
    ${findings.length ? "<h3>Findings</h3><table>" + findings.join("") + "</table>" : '<p class="hint">No rule findings.</p>'}
    ${hits.length ? "<h3>Watchlist hits</h3><table>" + hits.join("") + "</table>" : '<p class="hint">No watchlist hits.</p>'}</div>`);

  if (d.identity) {
    const i = d.identity;
    parts.push(`<div class="card"><h2>Extracted identity <span class="badge b-info">visible to analysts only</span></h2>` +
      kv([["Document type", i.document_type], ["Name", i.full_name], ["Date of birth", i.date_of_birth],
        ["ID number", i.id_number], ["Issued", i.issue_date], ["Expires", i.expiry_date], ["Nationality", i.nationality]]) + "</div>");
  }

  if ((d.audit_log || []).length) {
    parts.push(`<div class="card"><h2>Workflow trail</h2><ul class="timeline">` +
      d.audit_log.map((l) => `<li>${esc(l)}</li>`).join("") + "</ul></div>");
  }
  return parts.join("");
}

// CSP forbids style="..." attributes, so widths are applied through the DOM after insertion.
function applyWidths(root) {
  root.querySelectorAll("[data-width]").forEach((el) => { el.style.width = el.dataset.width + "%"; });
}

function setHtml(sel, html) {
  const el = $(sel);
  el.innerHTML = html;
  applyWidths(el);
}

function renderAudit(events) {
  return `<div class="card"><h2>Audit trail <span class="badge b-info">append-only</span></h2><ul class="timeline">` +
    events.map((e) => `<li><b>${esc(e.event_type)}</b> by ${esc(e.actor_id)} (${esc(e.actor_role)})<br>
      <small>${esc(e.ts_utc)}</small><pre>${esc(JSON.stringify(e.detail))}</pre></li>`).join("") + "</ul></div>";
}

// ---------------------------------------------------------------- sign-in

async function signIn(persona) {
  try {
    const r = await api("/demo/login", { method: "POST", body: { persona } });
    app.token = r.token; app.user = r.user_id; app.role = r.role;
    // Never leave one persona's data on screen after switching to another.
    for (const sel of ["#queue-list", "#queue-detail", "#lookup-result", "#all-list"]) $(sel).innerHTML = "";
    $("#whoami").textContent = `Signed in as ${r.user_id} (${r.role})`;
    document.querySelectorAll("#personas button").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.persona === persona)));
    showMsg(`Signed in as ${r.role}. Server-side role checks now apply to everything you do.`, true);
  } catch (e) { showMsg(e.message); }
}

async function loadPersonas() {
  try {
    const list = await api("/demo/personas");
    $("#personas").innerHTML = list.map((p) =>
      `<button data-persona="${esc(p.key)}" aria-pressed="false" title="${esc(p.can)}">${esc(p.title)}</button>`).join("");
    $("#personas").addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-persona]");
      if (b) signIn(b.dataset.persona);
    });
  } catch {
    $("#personas").innerHTML = '<span class="hint">Demo sign-in is disabled on this server.</span>';
  }
}

async function caseHtml(id) {
  const d = await api(`/cases/${encodeURIComponent(id)}/details`);
  return renderCase(d);
}

// ---------------------------------------------------------------- queue and decisions

async function loadQueue(keepMessage = false) {
  if (!keepMessage) showMsg("");
  try {
    const items = await api("/reviews/pending");
    $("#queue-list").innerHTML = items.length ? items.map((i) =>
      `<div class="item"><div><b>${esc(i.case_id)}</b> <span class="badge b-${i.review_type === "enhanced" ? "bad" : "warn"}">${esc(i.review_type)}</span><br>
       <span class="hint">${esc(i.summary_headline)}<br>Reasons: ${esc((i.reasons || []).join(", ") || "none")}</span></div>
       <button data-open="${esc(i.case_id)}">Open</button></div>`).join("")
      : '<p class="hint">The queue is empty. Submit one from the customer chat.</p>';
  } catch (e) { $("#queue-list").innerHTML = ""; showMsg(e.message); }
}

function decisionForm(id) {
  return `<div class="card decision"><h2>Your decision</h2>
      <label>Decision</label>
      <select class="dec"><option value="approve">approve</option><option value="reject">reject</option>
        <option value="request_info">request_info</option></select>
      <label>Notes (required unless approving)</label>
      <textarea class="notes" rows="3" maxlength="2000"></textarea>
      <button class="primary decide" data-case="${esc(id)}">Record decision</button></div>`;
}

async function openCase(id) {
  showMsg("");
  try {
    const html = await caseHtml(id);
    setHtml("#queue-detail", html + decisionForm(id));
    $("#queue-detail").scrollIntoView({ behavior: "smooth" });
  } catch (e) { showMsg(e.message); }
}

async function decide(id, form) {
  try {
    const r = await api(`/reviews/${encodeURIComponent(id)}/decision`, {
      method: "POST", body: { decision: $(".dec", form).value, notes: $(".notes", form).value } });
    showMsg(`Decision recorded: ${r.status}`, true);
    $("#queue-detail").innerHTML = ""; $("#lookup-result").innerHTML = "";
    loadQueue(true);
    if (!$("#tab-all").hidden) loadAll();   // refreshing clears messages, so show it again
    showMsg(`Decision recorded: ${r.status}`, true);
  } catch (e) { showMsg(e.message); }   // e.g. "analysts cannot approve enhanced cases"
}

// ---------------------------------------------------------------- all cases

async function loadAll() {
  showMsg("");
  try {
    const rows = await api("/cases?limit=100");
    $("#all-list").innerHTML = rows.length ? "<table class='cases'><tr><th>Case</th><th>Outcome</th><th>Handled by</th><th>Submitted by</th><th>Updated (UTC)</th><th></th></tr>" +
      rows.map((r) => `<tr><td>${esc(r.case_id)}</td><td>${badge(r.status)}</td><td>${esc(r.handled_by)}</td>
        <td>${esc(r.created_by)}</td><td>${esc(String(r.updated_at).slice(0, 16).replace("T", " "))}</td>
        <td><button data-view="${esc(r.case_id)}">View</button></td></tr>`).join("") + "</table>"
      : '<p class="hint">No cases yet.</p>';
  } catch (e) { $("#all-list").innerHTML = ""; showMsg(e.message); }
}

// ---------------------------------------------------------------- lookup

async function lookup() {
  const id = $("#lookup-id").value.trim();
  showMsg(""); $("#lookup-result").innerHTML = "";
  if (!id) return;
  try {
    const d = await api(`/cases/${encodeURIComponent(id)}/details`);
    let html = renderCase(d);
    // Same decision form as the queue, so a case opened from "All cases" can be decided too.
    if (d.status === "pending_review" && ["analyst", "senior_analyst"].includes(app.role)) html += decisionForm(id);
    try { html += renderAudit(await api(`/cases/${encodeURIComponent(id)}/audit`)); }
    catch (e) { html += `<div class="card hint">Audit trail: ${esc(e.message)} (only auditors and senior analysts may read it)</div>`; }
    setHtml("#lookup-result", html);
  } catch (e) { showMsg(e.message); }
}

// ---------------------------------------------------------------- wiring

function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  document.querySelectorAll(".tab").forEach((t) => { t.hidden = t.id !== "tab-" + name; });
  showMsg("");
  if (name === "queue") { if (app.token) loadQueue(); else showMsg("Sign in as a role (top right) to see the queue."); }
  if (name === "all") { if (app.token) loadAll(); else showMsg("Sign in as a role (top right) to see the cases."); }
}

document.querySelector(".tabs").addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-tab]");
  if (b) showTab(b.dataset.tab);
});
$("#refresh-queue").addEventListener("click", () => loadQueue());
$("#queue-list").addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-open]");
  if (b) openCase(b.dataset.open);
});
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("button.decide");
  if (b) decide(b.dataset.case, b.closest(".decision"));
});
$("#lookup-btn").addEventListener("click", lookup);
$("#refresh-all").addEventListener("click", () => loadAll());
$("#all-list").addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-view]");
  if (!b) return;
  $("#lookup-id").value = b.dataset.view;
  showTab("lookup");
  lookup();
});

loadPersonas();
