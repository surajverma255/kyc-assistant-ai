"use strict";
// Customer chat. Same rules as the staff UI: no inline scripts, and every piece of text goes
// into the page with textContent (never innerHTML), because both sides of the chat are untrusted.

const $ = (sel) => document.querySelector(sel);
const app = { token: sessionStorage.getItem("cust_token") };
const GREETING = "Hi, I'm the KYC Assistant AI. I verify your identity to open your Demo Bank account, and our team reviews anything that needs a human decision. " +
  "To start, upload a photo of your ID using the panel on the right, or ask me a question.";
const CHIPS = ["What documents can I use?", "Why do you ask about source of funds?",
  "Check my application status", "I'd like to talk to a person"];

function toast(text, ok = false) {
  const el = $("#toast");
  el.textContent = text; el.className = "toast" + (ok ? " ok" : ""); el.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => { el.hidden = true; }, 5000);
}

async function api(path, { method = "GET", body, raw } = {}) {
  const headers = {};
  if (app.token) headers.Authorization = "Bearer " + app.token;
  if (body) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method, headers, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  let data = null;
  try { data = await res.json(); } catch { /* empty */ }
  if (!res.ok) {
    const d = data && data.detail;
    const err = new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map((e) => e.msg).join("; ") : `Request failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return data;
}

// **bold** from the model becomes <strong>, built with DOM nodes (never innerHTML).
function fillRich(el, text) {
  String(text).split(/(\*\*[^*]+\*\*)/).forEach((part) => {
    if (part.length > 4 && part.startsWith("**") && part.endsWith("**")) {
      const s = document.createElement("strong"); s.textContent = part.slice(2, -2); el.appendChild(s);
    } else if (part) { el.appendChild(document.createTextNode(part)); }
  });
}

function showTyping(on) {
  const old = $("#typing");
  if (old) old.remove();
  document.querySelectorAll(".orb").forEach((o) => o.classList.toggle("thinking", on));
  if (!on) return;
  const d = document.createElement("div");
  d.id = "typing"; d.className = "msg bot typing";
  for (let k = 0; k < 3; k++) d.appendChild(document.createElement("i"));
  $("#log").appendChild(d);
  $("#log").scrollTop = $("#log").scrollHeight;
}

function addMessage(kind, text, tools) {
  const log = $("#log");
  const div = document.createElement("div");
  div.className = "msg " + kind;
  if (kind === "bot") fillRich(div, text); else div.textContent = text;
  log.appendChild(div);
  if (tools && tools.length) {
    const t = document.createElement("div");
    t.className = "tools";
    t.textContent = "Assistant used: " + tools.join(", ");
    log.appendChild(t);
  }
  log.scrollTop = log.scrollHeight;
}

async function signIn() {
  if (app.token) return;
  const r = await api("/demo/login", { method: "POST", body: { persona: "customer" } });
  app.token = r.token;
  sessionStorage.setItem("cust_token", r.token);
}

function renderState(s) {
  $("#st-doc").classList.toggle("done", s.document_uploaded || !!s.reference);
  $("#st-info").classList.toggle("done", s.details_missing.length === 0);
  $("#missing").textContent = s.details_missing.length && s.details_missing.length < 5
    ? `(${s.details_missing.length} left)` : "";
  $("#st-sub").classList.toggle("done", !!s.reference);
  const box = $("#status");
  if (s.reference) {
    box.hidden = false;
    box.className = "status " + (s.status.headline.includes("complete") ? "ok" : "warn");
    box.textContent = "";
    const b = document.createElement("b"); b.textContent = s.status.headline;
    const p = document.createElement("span"); p.textContent = s.status.detail;
    const r = document.createElement("small"); r.textContent = " Reference: " + s.reference;
    box.append(b, p, document.createElement("br"), r);
  } else { box.hidden = true; }
}

async function refresh() {
  const s = await api("/customer/state");
  renderState(s);
  return s;
}

async function send(text) {
  const btn = $("#send"), input = $("#input");
  btn.disabled = input.disabled = true;
  addMessage("me", text);
  showTyping(true);
  try {
    const r = await api("/customer/chat", { method: "POST", body: { message: text } });
    addMessage("bot", r.reply, r.steps);
  } catch (e) {
    // The server's own messages for these are customer-safe, so show them; hide anything else.
    const safe = [400, 401, 413, 429, 503].includes(e.status);
    addMessage("sys", safe ? e.message : "Sorry, something went wrong. Please try again.");
  } finally {
    showTyping(false);
    btn.disabled = input.disabled = false; input.focus();
    refresh().catch(() => {});
  }
}

// Generated documents are already text on the page, so on a small free host they are sent as text
// (no image recognition, no memory spike). Real photos still go through the OCR endpoint.
async function uploadGenerated(text, label) {
  try {
    await api("/customer/upload-generated", { method: "POST", body: { text } });
    addMessage("sys", `Uploaded: ${label}`);
    await refresh();
    await send("I've uploaded my document.");
  } catch (e) {
    addMessage("sys", "Upload failed: " + e.message);
    toast(e.message);
  }
}

async function uploadBlob(blob, label) {
  try {
    await api("/customer/upload", { method: "POST", raw: blob });
    addMessage("sys", `Uploaded: ${label}`);
    await refresh();
    await send("I've uploaded my document.");
  } catch (e) {
    addMessage("sys", "Upload failed: " + e.message);   // visible in the chat, not only a short toast
    toast(e.message);
  }
}

// ---------------------------------------------------------------- generated documents

const gen = { doc: null, blob: null };

async function regenerate() {
  gen.doc = DocGen.generate($("#gen-scn").value, $("#gen-type").value);
  DocGen.render(gen.doc, $("#gen-canvas"));
  gen.blob = await DocGen.toBlob($("#gen-canvas"));
  const box = $("#gen-drag"); box.classList.remove("fresh"); void box.offsetWidth; box.classList.add("fresh");
  const key = gen.doc.scenario;
  $("#gen-tests").textContent = (DocGen.SCENARIOS[key].label) + ": " + DocGen.SCENARIOS[key].tests;
}

function useGenerated() {
  if (!gen.doc) return;
  uploadGenerated(DocGen.toText(gen.doc), `generated ${gen.doc.type.replace("_", " ")} (${DocGen.SCENARIOS[gen.doc.scenario].label})`);
}

function initGenerator() {
  const sel = $("#gen-scn");
  for (const [key, s] of Object.entries(DocGen.SCENARIOS)) sel.add(new Option(s.label, key));
  sel.add(new Option("Surprise me (random problem)", "surprise"));
  sel.addEventListener("change", regenerate);
  $("#gen-type").addEventListener("change", regenerate);
  $("#gen-new").addEventListener("click", regenerate);
  $("#gen-use").addEventListener("click", useGenerated);
  $("#gen-drag").addEventListener("dragstart", (ev) => {
    ev.dataTransfer.setData("text/x-demo-doc", "generated");
    ev.dataTransfer.effectAllowed = "copy";
    ev.dataTransfer.setDragImage($("#gen-canvas"), 20, 20);
  });
  regenerate();
}

// The whole chat card is a drop target: for the generated document and for real files.
function initDropTarget() {
  const chat = document.querySelector(".chat");
  const note = document.createElement("div");
  note.className = "dropnote"; note.textContent = "Drop the document to upload it";
  chat.appendChild(note);
  const over = (ev) => { ev.preventDefault(); ev.dataTransfer.dropEffect = "copy"; chat.classList.add("dropping"); };
  chat.addEventListener("dragenter", over);
  chat.addEventListener("dragover", over);
  chat.addEventListener("dragleave", (ev) => { if (!chat.contains(ev.relatedTarget)) chat.classList.remove("dropping"); });
  chat.addEventListener("drop", (ev) => {
    ev.preventDefault(); chat.classList.remove("dropping");
    const dt = ev.dataTransfer;
    if (dt.types.includes("text/x-demo-doc")) { useGenerated(); return; }
    const f = dt.files && dt.files[0];
    if (f) uploadBlob(f, f.name);
  });
  // A file dropped outside the chat must not navigate the page away.
  for (const t of ["dragover", "drop"]) window.addEventListener(t, (ev) => { if (!chat.contains(ev.target)) ev.preventDefault(); });
}

$("#form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const input = $("#input"); const text = input.value.trim();
  if (!text) return;
  input.value = "";
  send(text);
});

$("#file").addEventListener("change", (ev) => {
  const f = ev.target.files[0];
  if (f) uploadBlob(f, f.name);
  ev.target.value = "";
});


$("#chips").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (b) send(b.textContent);
});

$("#restart").addEventListener("click", () => {
  // A demo customer who has submitted is "under review" and cannot submit again, so the
  // easy way to try another scenario is a new demo customer (new id, empty chat).
  sessionStorage.removeItem("cust_token");
  location.reload();
});

(async function init() {
  initGenerator();
  initDropTarget();
  for (const text of CHIPS) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = text;
    $("#chips").appendChild(b);
  }
  try {
    try { await signIn(); await refresh(); }
    catch (e) {                      // an expired token: start a fresh demo customer once
      if (e.status !== 401) throw e;
      sessionStorage.removeItem("cust_token"); app.token = null; await signIn();
    }
    const s = await refresh();
    addMessage("bot", GREETING);
    for (const m of s.messages) addMessage(m.role === "human" ? "me" : "bot", m.content);
  } catch (e) {
    sessionStorage.removeItem("cust_token"); app.token = null;
    addMessage("sys", "The demo is not available right now (customer sign-in is disabled on this server).");
  }
})();
