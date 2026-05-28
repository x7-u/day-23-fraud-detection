// Day 23. Fraud detection front-end.
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const STORAGE_KEY = "day23.lastResult.v1";

function getCsrf() {
  const m = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}
function gbp(n, ccy = "GBP") {
  if (n === null || n === undefined || isNaN(n)) return `${ccy} n/a`;
  return ccy + " " + Number(n).toLocaleString("en-GB",
    { minimumFractionDigits: 0, maximumFractionDigits: 2 });
}

let currentRunId = null;

function setRunStatus(msg, ok = true) {
  const el = $("#run-status");
  if (!el) return;
  el.hidden = !msg;
  el.textContent = msg || "";
  el.style.borderLeftColor = ok ? "var(--red)" : "var(--amber)";
}

function addTxRow(values = {}) {
  const tbody = $("#ledger-table tbody");
  const i = tbody.children.length + 1;
  const tr = document.createElement("tr");
  tr.innerHTML = `
    <td><input data-k="transaction_id" value="${values.transaction_id || 'TX-' + i.toString().padStart(4, '0')}"></td>
    <td><input data-k="date_time" type="datetime-local" value="${(values.date_time || '').slice(0, 16)}"></td>
    <td><input data-k="amount" type="number" step="any" value="${values.amount ?? ''}"></td>
    <td><input data-k="currency" value="${values.currency || 'GBP'}" style="text-transform:uppercase"></td>
    <td><input data-k="counterparty" value="${values.counterparty || ''}"></td>
    <td><input data-k="description" value="${values.description || ''}"></td>
    <td><input data-k="posted_by" value="${values.posted_by || ''}"></td>
    <td><button class="rm-btn" type="button">X</button></td>
  `;
  tr.querySelector(".rm-btn").addEventListener("click", () => tr.remove());
  tbody.appendChild(tr);
}

function clearTxs() { $("#ledger-table tbody").innerHTML = ""; }

function readForm() {
  const out = {
    company_name: $("#f-company").value,
    period_label: $("#f-period").value,
    base_currency: $("#f-currency").value,
    transactions: [],
    thresholds: {},
  };
  $$("#ledger-table tbody tr").forEach(tr => {
    const o = {};
    $$("input", tr).forEach(el => {
      if (!el.dataset.k) return;
      let v = el.value;
      if (el.dataset.k === "currency") v = v.toUpperCase();
      if (el.dataset.k === "date_time" && v) {
        // datetime-local returns YYYY-MM-DDTHH:MM; pipeline accepts that
      }
      o[el.dataset.k] = v;
    });
    if (o.transaction_id && o.amount) out.transactions.push(o);
  });
  ["round_threshold", "duplicate_window_days", "sequential_min_count",
   "sequential_window_hours", "first_time_min_amount",
   "off_hours_start", "off_hours_end"].forEach(k => {
    const el = $(`#audit-form [name="${k}"]`);
    if (el) out.thresholds[k] = el.value;
  });
  return out;
}

function applyForm(values) {
  $("#f-company").value = values.company_name || "";
  $("#f-period").value = values.period_label || "2026-03";
  $("#f-currency").value = values.base_currency || "GBP";
  clearTxs();
  (values.transactions || []).forEach(t => addTxRow(t));
  const th = values.thresholds || {};
  ["round_threshold", "duplicate_window_days", "sequential_min_count",
   "sequential_window_hours", "first_time_min_amount",
   "off_hours_start", "off_hours_end"].forEach(k => {
    const el = $(`#audit-form [name="${k}"]`);
    if (el && th[k] !== undefined) el.value = th[k];
  });
}

async function loadSample(sid) {
  setRunStatus("Loading sample...");
  try {
    const r = await fetch(`/api/samples/${encodeURIComponent(sid)}`);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json();
    applyForm(data);
    setRunStatus(`Sample loaded: ${sid}. Press RUN DETECTION.`);
  } catch (e) {
    setRunStatus("Sample load failed: " + e.message, false);
  }
}

function renderSummary(r) {
  const sc = r.severity_counts || {};
  const cards = [
    {lab: "TRANSACTIONS", val: r.total_transactions, cls: "", sub: "in ledger"},
    {lab: "FLAGGED", val: r.total_flagged,
     cls: r.total_flagged > 0 ? "amber" : "green",
     sub: `${(r.total_flagged / r.total_transactions * 100 || 0).toFixed(1)}% of total`},
    {lab: "HIGH SEVERITY", val: sc.high || 0, cls: sc.high ? "red" : "green",
     sub: "review immediately"},
    {lab: "MEDIUM", val: sc.medium || 0, cls: sc.medium ? "amber" : "green",
     sub: "review this week"},
    {lab: "LOW", val: sc.low || 0, cls: "green", sub: "log for trend"},
  ];
  $("#summary-row").innerHTML = cards.map(c => `
    <div class="cell">
      <div class="lab">${c.lab}</div>
      <div class="val ${c.cls}">${c.val}</div>
      <div class="sub">${c.sub}</div>
    </div>`).join("");
}

function renderFlagged(r) {
  const rows = r.flagged.map(f => {
    const t = f.transaction;
    const rules = f.flags.map(x => x.rule_id).join(", ");
    const reasons = f.flags.map(x => x.reason).join(" / ");
    return `<tr class="${f.aggregate_severity}">
      <td>${t.transaction_id}</td>
      <td>${(t.date_time || '').replace('T', ' ')}</td>
      <td class="num">${gbp(t.amount, r.base_currency)}</td>
      <td>${t.counterparty}</td>
      <td class="sev ${f.aggregate_severity}">${f.aggregate_severity.toUpperCase()}</td>
      <td>${rules}</td>
      <td>${reasons}</td>
    </tr>`;
  }).join("");
  $("#tab-flagged").innerHTML = `
    <table class="fin-table">
      <thead><tr>
        <th>TX</th><th>WHEN</th><th class="num">AMOUNT</th>
        <th>COUNTERPARTY</th><th>SEV</th><th>RULES</th><th>REASONS</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function renderNotes(inv) {
  if (!inv) {
    $("#tab-notes").innerHTML = `<div class="empty">No AI notes drafted.</div>`;
    return;
  }
  const cards = (inv.notes || []).map(n => `
    <div class="investigation-card">
      <div class="head">
        <span class="tx-id">${n.transaction_id || "(no id)"}</span>
        <span class="conf ${(n.confidence_level || 'low').toLowerCase()}">${(n.confidence_level || 'low').toUpperCase()}</span>
      </div>
      <div class="what">${n.what_to_investigate || ""}</div>
      <div class="controls"><b>Controls:</b> ${n.controls_implicated || "(none cited)"}</div>
      <ul class="evidence">
        ${(n.next_evidence || []).map(e => `<li>${e}</li>`).join("")}
      </ul>
    </div>`).join("");
  $("#tab-notes").innerHTML = `
    <div style="background:var(--bg-deep);border-left:3px solid var(--cyan);padding:10px 14px;margin-bottom:14px;font-family:var(--sans);font-style:italic;color:var(--ink-soft)">${inv.summary || ""}</div>
    ${cards}
    <p style="font-family:var(--mono);font-size:11px;color:var(--ink-faint);margin-top:14px">
      Drafted by ${inv.provider === "deepseek" ? "DeepSeek V4" : "deterministic fallback"}.
      Cost USD ${(inv.stats?.cost_usd || 0).toFixed(5)}.
    </p>`;
}

function renderRules(r) {
  const total = Object.values(r.rule_counts).reduce((a, b) => a + b, 0) || 0;
  const sorted = Object.entries(r.rule_counts || {}).sort((a, b) => b[1] - a[1]);
  const rows = sorted.map(([k, v]) => `
    <tr><td>${k}</td><td class="num">${v}</td>
        <td class="num">${total ? (v / total * 100).toFixed(1) : 0}%</td></tr>`).join("");
  $("#tab-rules").innerHTML = `
    <table class="fin-table">
      <thead><tr><th>RULE</th><th class="num">HITS</th><th class="num">% OF ALL HITS</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function renderCharts(rid) {
  $("#ch-sev").src = `/api/charts/${rid}/severity.png?t=${Date.now()}`;
  $("#ch-rules").src = `/api/charts/${rid}/rules.png?t=${Date.now()}`;
  $("#ch-top").src = `/api/charts/${rid}/top.png?t=${Date.now()}`;
}

function renderResult(payload) {
  currentRunId = payload.run_id;
  $("#empty").hidden = true;
  $("#result").hidden = false;
  renderSummary(payload.result);
  renderFlagged(payload.result);
  renderNotes(payload.investigation);
  renderRules(payload.result);
  renderCharts(payload.run_id);
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(payload)); } catch (e) {}
}

function activateTab(name) {
  $$(".tab").forEach(t => t.classList.toggle("active", t.dataset.tab === name));
  ["flagged", "notes", "rules", "charts"].forEach(n => {
    const p = $(`#tab-${n}`);
    if (p) p.hidden = (n !== name);
  });
}

async function runCompute(e) {
  if (e) e.preventDefault();
  const form = readForm();
  const skipAi = $("#f-skip-ai").checked;
  const btn = $("#run-btn");
  btn.disabled = true;
  setRunStatus("Running detection...");
  try {
    const r = await fetch("/api/analyse", {
      method: "POST", credentials: "same-origin",
      headers: {"Content-Type": "application/json", "X-CSRF-Token": getCsrf()},
      body: JSON.stringify({fraud: form, skip_ai: skipAi}),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({error: r.statusText}));
      throw new Error(err.error || `HTTP ${r.status}`);
    }
    const payload = await r.json();
    renderResult(payload);
    setRunStatus(`OK. Run ${payload.run_id}. ${payload.elapsed_ms} ms.`);
  } catch (err) {
    setRunStatus("Failed: " + err.message, false);
  } finally {
    btn.disabled = false;
  }
}

async function runExport(e) {
  e.preventDefault();
  if (!currentRunId) { setRunStatus("Run detection first.", false); return; }
  setRunStatus("Building exports...");
  try {
    const fd = new FormData(); fd.append("run_id", currentRunId);
    const r = await fetch("/api/export", {
      method: "POST", credentials: "same-origin",
      headers: {"X-CSRF-Token": getCsrf()}, body: fd,
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({error: r.statusText}));
      throw new Error(err.error || `HTTP ${r.status}`);
    }
    const data = await r.json();
    const map = {
      "dl-xlsx": data.xlsx, "dl-flagged": data.flagged_csv,
      "dl-rules": data.rules_csv, "dl-notes": data.notes_csv,
    };
    const fname = map[e.currentTarget.id];
    if (!fname) { setRunStatus("Export complete."); return; }
    window.location.href = `/api/download/${encodeURIComponent(fname)}`;
    setRunStatus(`Downloaded ${fname}.`);
  } catch (err) {
    setRunStatus("Export failed: " + err.message, false);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("#audit-form").addEventListener("submit", runCompute);
  $$(".chip[data-sample]").forEach(c =>
    c.addEventListener("click", () => loadSample(c.dataset.sample)));
  $$(".tab").forEach(t =>
    t.addEventListener("click", () => activateTab(t.dataset.tab)));
  $("#add-tx-btn").addEventListener("click", () => addTxRow());
  ["dl-xlsx", "dl-flagged", "dl-rules", "dl-notes"].forEach(id => {
    const b = $(`#${id}`); if (b) b.addEventListener("click", runExport);
  });
  try {
    const cached = localStorage.getItem(STORAGE_KEY);
    if (cached) {
      const payload = JSON.parse(cached);
      if (payload?.result) {
        applyForm(payload.inputs || {});
        renderResult(payload);
        setRunStatus(`Restored cached run ${payload.run_id}.`);
      }
    }
  } catch (e) {}
  if ($("#ledger-table tbody").children.length === 0) addTxRow();
});
