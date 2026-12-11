from __future__ import annotations

from pathlib import Path
from typing import List

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from shortlistd.config import load_config
from shortlistd.db import JobDatabase
from shortlistd.llm import LLMRouter
from shortlistd.outreach import generate_outreach_drafts, save_gmail_draft
from shortlistd.pipeline import process_records, run_pipeline
from shortlistd.qa_helper import answer_questions
from shortlistd.scrapers.inbox import parse_manual_or_whatsapp_text
from shortlistd.tailor import generate_tailored_resume


class IngestPayload(BaseModel):
    text: str
    company: str = ""
    title: str = ""
    source_label: str = "manual_drop"


class StatusPayload(BaseModel):
    status: str


class QuestionPayload(BaseModel):
    questions: List[str]
    job_context: str = ""


class SaveDraftPayload(BaseModel):
    recipient: str = ""
    subject: str = ""
    body: str = ""


DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>shortlistd — Job Search Autopilot</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --muted:#94a3b8; --text:#f8fafc; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --bd:#334155; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; background:var(--bg); color:var(--text); }
  header { padding:16px 24px; border-bottom:1px solid var(--bd); display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }
  .brand { font-size:20px; font-weight:700; letter-spacing:-0.4px; }
  .brand span { color:var(--accent); }
  .pill { font-size:12px; padding:4px 10px; border-radius:999px; background:#0ea5e922; color:var(--accent); border:1px solid #38bdf844; }
  .wrap { max-width:1280px; margin:0 auto; padding:20px 24px; display:grid; gap:18px; }
  .grid-2 { display:grid; grid-template-columns:1fr 1fr; gap:18px; }
  @media (max-width:900px){ .grid-2{ grid-template-columns:1fr; } }
  .card { background:var(--card); border:1px solid var(--bd); border-radius:12px; padding:16px; }
  h2 { margin:0 0 10px 0; font-size:15px; color:#e2e8f0; }
  button { cursor:pointer; background:var(--accent); color:#0f172a; font-weight:600; border:none; border-radius:8px; padding:8px 14px; font-size:13px; }
  button.sec { background:#334155; color:var(--text); }
  button.ok { background:#16a34a; color:#fff; }
  button:disabled { opacity:0.6; cursor:not-allowed; }
  textarea, select, input { width:100%; background:#0f172a; color:var(--text); border:1px solid var(--bd); border-radius:8px; padding:8px 10px; font-size:13px; font-family:inherit; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { padding:10px 8px; border-bottom:1px solid var(--bd); text-align:left; vertical-align:top; }
  th { color:var(--muted); font-weight:600; font-size:12px; text-transform:uppercase; }
  a { color:var(--accent); text-decoration:none; }
  .score { font-weight:700; padding:2px 8px; border-radius:6px; display:inline-block; }
  .s-hi { background:#22c55e22; color:#4ade80; }
  .s-mid { background:#f59e0b22; color:#fbbf24; }
  .s-lo { background:#64748b22; color:#cbd5e1; }
  .row-actions { display:flex; gap:6px; flex-wrap:wrap; }
  .qa-item { background:#0f172a; border:1px solid var(--bd); border-radius:8px; padding:12px; margin-top:10px; }
  .muted { color:var(--muted); font-size:12px; }
  pre { white-space:pre-wrap; font-family:inherit; margin:6px 0 0 0; font-size:12.5px; color:#e2e8f0; }
  .modal-bg { display:none; position:fixed; inset:0; background:rgba(2,6,23,0.78); z-index:999; align-items:center; justify-content:center; padding:16px; }
  .modal { background:var(--card); border:1px solid var(--bd); border-radius:14px; max-width:760px; width:100%; max-height:88vh; overflow-y:auto; padding:20px; box-shadow:0 24px 64px rgba(0,0,0,0.6); }
  .links-bar { display:flex; gap:8px; flex-wrap:wrap; margin:10px 0; }
</style>
</head>
<body>
<header>
  <div style="display:flex;align-items:center;gap:12px;">
    <div class="brand">short<span>listd</span></div>
    <span class="pill" id="llmPill">LLM: checking...</span>
    <span class="pill" id="profilePill">Profile: loading...</span>
  </div>
  <div style="display:flex;gap:8px;flex-wrap:wrap;">
    <button id="runBtn" onclick="runDiscovery()">▶ Run Discovery</button>
    <button id="saveAllBtn" class="sec" onclick="saveAllDrafts()">✉ Save Drafts for All</button>
    <button class="sec" onclick="window.location='/api/export/csv'">⬇ Export CSV</button>
  </div>
</header>

<div class="wrap">
  <div class="grid-2">
    <div class="card">
      <h2>📥 Manual JD / WhatsApp Drop Box</h2>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">
        <input id="dropCompany" placeholder="Company (optional — auto-detected)" />
        <input id="dropTitle" placeholder="Role Title (optional — auto-detected)" />
      </div>
      <textarea id="dropText" rows="3" placeholder="Paste any JD text, job URL, or WhatsApp group export..."></textarea>
      <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <span class="muted" id="dropMsg">Auto-extracts links, HR emails, scores fit, and tailors ≥ 7/10.</span>
        <button onclick="ingestDrop()">Ingest & Score</button>
      </div>
    </div>

    <div class="card">
      <h2>💬 Screening Q&A Helper (v1.1 Extension Ready)</h2>
      <textarea id="qaInput" rows="4" placeholder="Paste one screening question per line (e.g. 'Explain your most difficult project', 'What is your notice period?')"></textarea>
      <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <span class="muted" id="qaHint">Matches qa_bank.yaml + resume (+ optional LLM).</span>
        <button onclick="solveQA()">Generate Answers</button>
      </div>
      <div id="qaOut"></div>
    </div>
  </div>

  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:10px;">
      <h2>🎯 Discovered & Scored Roles (<span id="jobCount">0</span>)</h2>
      <div style="display:flex;gap:8px;align-items:center;">
        <select id="minScore" onchange="loadJobs()" style="width:auto;">
          <option value="0">All stored (≥ 5.0)</option>
          <option value="7" selected>Score ≥ 7.0 (Tailored)</option>
          <option value="8">Score ≥ 8.0</option>
        </select>
        <select id="statusFilter" onchange="loadJobs()" style="width:auto;">
          <option value="all">All statuses</option>
          <option value="new">New</option>
          <option value="applied">Applied</option>
          <option value="interviewing">Interviewing</option>
        </select>
      </div>
    </div>
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr><th>Score</th><th>Company & Role</th><th>Track</th><th>Mode / Tier</th><th>Status</th><th>Actions</th></tr>
        </thead>
        <tbody id="jobsBody"></tbody>
      </table>
    </div>
  </div>
</div>

<!-- Centered Outreach Modal -->
<div class="modal-bg" id="draftModal" onclick="if(event.target===this) closeModal()">
  <div class="modal">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
      <h2 id="draftTitle" style="margin:0;">Outreach & Referral Pack</h2>
      <button class="sec" onclick="closeModal()">✕ Close</button>
    </div>
    <div class="links-bar" id="recruiterLinks"></div>
    <div class="qa-item" id="gmailSaveBox">
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
        <input id="draftTo" placeholder="Recruiter email (leave blank to fill in Gmail, or paste from RocketReach)" style="flex:1;min-width:220px;" />
        <button id="saveGmailBtn" onclick="saveCurrentGmailDraft()">✉ Save to Gmail Drafts</button>
      </div>
      <div class="muted" id="gmailStatusMsg" style="margin-top:6px;">Attaches your 1-page tailored PDF automatically. Each job saves once to prevent duplicate emails.</div>
    </div>
    <div id="draftBody"></div>
  </div>
</div>

<script>
let activeJobId = null;
let activeColdDraft = null;

function esc(s) {
  return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function copyText(btn, txt) {
  navigator.clipboard.writeText(txt);
  const old = btn.textContent;
  btn.textContent = '✓ Copied';
  setTimeout(() => btn.textContent = old, 1500);
}
function closeModal() {
  document.getElementById('draftModal').style.display = 'none';
}
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

async function loadStatus() {
  const r = await fetch('/api/status');
  const d = await r.json();
  document.getElementById('llmPill').textContent = 'LLM: ' + d.llm_provider;
  document.getElementById('profilePill').textContent = d.using_example_profile ? 'Profile: Example' : 'Profile: Private';
  if (d.llm_provider === 'deterministic') {
    document.getElementById('qaHint').textContent = 'Offline mode: using qa_bank.yaml + resume matcher (add Ollama or free Gemini/NVIDIA key in .env for AI synthesis).';
  }
}
async function loadJobs() {
  const ms = document.getElementById('minScore').value;
  const st = document.getElementById('statusFilter').value;
  const r = await fetch(`/api/jobs?min_score=${ms}&status=${st}`);
  const d = await r.json();
  document.getElementById('jobCount').textContent = d.jobs.length;
  const tb = document.getElementById('jobsBody');
  tb.innerHTML = d.jobs.map(j => {
    const scCls = j.fit_score >= 8 ? 's-hi' : (j.fit_score >= 7 ? 's-mid' : 's-lo');
    const pdfBtn = j.tailored_pdf ? `<a href="/api/jobs/${j.id}/pdf" target="_blank"><button class="sec">1-Pg PDF</button></a>` : `<button onclick="tailorJob('${j.id}')">Tailor CV</button>`;
    return `<tr>
      <td><span class="score ${scCls}">${j.fit_score.toFixed(1)}</span></td>
      <td><strong>${esc(j.company)}</strong><br><a href="${esc(j.url)}" target="_blank">${esc(j.title)}</a><div class="muted">${esc(j.source)}</div></td>
      <td>${esc(j.matched_track)}</td>
      <td>${esc(j.work_mode)}<br><span class="muted">${esc(j.location_tier)} · ${esc(j.location || 'Unspecified')}</span></td>
      <td>
        <select onchange="setStatus('${j.id}', this.value)" style="width:120px;">
          ${['new','applied','interviewing','rejected','offer'].map(s => `<option value="${s}" ${j.status===s?'selected':''}>${s}</option>`).join('')}
        </select>
      </td>
      <td><div class="row-actions">${pdfBtn}<button class="sec" onclick="viewDrafts('${j.id}')">Outreach</button><button class="sec" title="Delete" onclick="delJob('${j.id}')">🗑</button></div></td>
    </tr>`;
  }).join('');
}
async function runDiscovery() {
  const btn = document.getElementById('runBtn');
  btn.disabled = true; btn.textContent = '⏳ Running...';
  try {
    const r = await fetch('/api/run', {method:'POST'});
    const d = await r.json();
    const srcCount = Object.keys(d.sources_summary || {}).length;
    alert(`Fetched ${d.fetched} jobs across ${srcCount} sources -> Stored ${d.stored} relevant (${d.new} new) -> Tailored ${d.tailored} (>=7/10). LLM: ${d.llm_provider}`);
    await loadJobs();
  } finally { btn.disabled = false; btn.textContent = '▶ Run Discovery'; }
}
async function saveAllDrafts() {
  const btn = document.getElementById('saveAllBtn');
  btn.disabled = true; btn.textContent = '⏳ Saving Drafts...';
  try {
    const r = await fetch('/api/drafts/save-all', {method:'POST'});
    const d = await r.json();
    let msg = `Gmail Drafts — Newly saved: ${d.saved}, Already saved (skipped): ${d.already_saved}, Failed: ${d.failed}`;
    if (d.error_sample) msg += `\n\nError detail: ${d.error_sample}`;
    alert(msg);
  } finally { btn.disabled = false; btn.textContent = '✉ Save Drafts for All'; }
}
async function ingestDrop() {
  const text = document.getElementById('dropText').value.trim();
  if (!text) return;
  const company = document.getElementById('dropCompany').value.trim();
  const title = document.getElementById('dropTitle').value.trim();
  const r = await fetch('/api/ingest', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({text, company, title})});
  const d = await r.json();
  document.getElementById('dropMsg').textContent = `Ingested ${d.fetched} item(s), New: ${d.new}, Tailored: ${d.tailored}`;
  document.getElementById('dropText').value = '';
  document.getElementById('dropCompany').value = '';
  document.getElementById('dropTitle').value = '';
  await loadJobs();
}
async function setStatus(id, status) {
  await fetch(`/api/jobs/${id}/status`, {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({status})});
}
async function delJob(id) {
  await fetch(`/api/jobs/${id}`, {method:'DELETE'});
  await loadJobs();
}
async function tailorJob(id) {
  await fetch(`/api/jobs/${id}/tailor`, {method:'POST'});
  await loadJobs();
}
async function viewDrafts(id) {
  activeJobId = id;
  const r = await fetch(`/api/jobs/${id}/drafts`);
  const d = await r.json();
  document.getElementById('draftTitle').textContent = `Outreach — ${d.company} (${d.title})`;
  const qComp = encodeURIComponent(d.company || '');
  document.getElementById('recruiterLinks').innerHTML = `
    <a href="https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent((d.company||'') + ' recruiter talent')}" target="_blank"><button class="sec">🔍 LinkedIn Recruiters</button></a>
    <a href="https://www.linkedin.com/search/results/people/?keywords=${qComp}&network=%5B%22S%22%5D" target="_blank"><button class="sec">🤝 2nd-Degree Warm Intros</button></a>
    <a href="https://rocketreach.co/search?keyword=${qComp}" target="_blank"><button class="sec">📧 RocketReach Emails</button></a>
  `;
  const cold = (d.drafts || []).find(x => x.channel === 'cold_email') || (d.drafts || [])[0] || null;
  activeColdDraft = cold;
  document.getElementById('draftTo').value = cold?.recipient || '';
  const gBtn = document.getElementById('saveGmailBtn');
  const gMsg = document.getElementById('gmailStatusMsg');
  if (d.gmail_already_saved) {
    gBtn.disabled = true; gBtn.className = 'ok'; gBtn.textContent = '✓ Already Saved to Gmail';
    gMsg.textContent = 'A Gmail draft for this job has already been saved (deduplicated).';
  } else {
    gBtn.disabled = false; gBtn.className = ''; gBtn.textContent = '✉ Save to Gmail Drafts';
    gMsg.textContent = 'Attaches your 1-page tailored PDF automatically. Each job saves once.';
  }

  document.getElementById('draftBody').innerHTML = (d.drafts || []).map((dr, idx) => `
    <div class="qa-item">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <div><strong>${esc(dr.channel)}</strong> <span class="muted">· ${esc(dr.subject)}</span></div>
        <button class="sec" onclick="copyDraft(${idx}, this)">📋 Copy</button>
      </div>
      <pre id="dr_body_${idx}">${esc(dr.body)}</pre>
    </div>
  `).join('') || '<div class="muted">No drafts yet—click Tailor CV first.</div>';
  window._lastDrafts = d.drafts || [];
  document.getElementById('draftModal').style.display = 'flex';
}
function copyDraft(idx, btn) {
  const dr = (window._lastDrafts || [])[idx];
  if (dr) copyText(btn, dr.body);
}
async function saveCurrentGmailDraft() {
  if (!activeJobId || !activeColdDraft) return;
  const toAddr = document.getElementById('draftTo').value.trim();
  const gBtn = document.getElementById('saveGmailBtn');
  const gMsg = document.getElementById('gmailStatusMsg');
  gBtn.disabled = true; gBtn.textContent = '⏳ Saving...';
  try {
    const r = await fetch(`/api/jobs/${activeJobId}/save-gmail-draft`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({recipient: toAddr, subject: activeColdDraft.subject, body: activeColdDraft.body})
    });
    const d = await r.json();
    if (d.ok) {
      gBtn.className = 'ok'; gBtn.textContent = '✓ Saved to Gmail Drafts';
      gMsg.textContent = d.detail || 'Saved to Gmail Drafts!';
    } else {
      gBtn.disabled = false; gBtn.textContent = '✉ Save to Gmail Drafts';
      gMsg.textContent = 'Error: ' + (d.detail || 'Could not save draft');
    }
  } catch (e) {
    gBtn.disabled = false; gBtn.textContent = '✉ Save to Gmail Drafts';
    gMsg.textContent = 'Request failed: ' + e.message;
  }
}
async function solveQA() {
  const lines = document.getElementById('qaInput').value.split('\\n').map(s=>s.trim()).filter(Boolean);
  if (!lines.length) return;
  const r = await fetch('/api/answer-questions', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({questions: lines})});
  const d = await r.json();
  window._lastAnswers = d.answers || [];
  document.getElementById('qaOut').innerHTML = d.answers.map((a, idx) => `
    <div class="qa-item">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <strong>${esc(a.question)}</strong>
        <div style="display:flex;gap:6px;align-items:center;"><span class="muted">${esc(a.source)}</span><button class="sec" onclick="copyText(this, window._lastAnswers[${idx}].answer)">📋 Copy</button></div>
      </div>
      <pre>${esc(a.answer)}</pre>
    </div>
  `).join('');
}
loadStatus();
loadJobs();
</script>
</body>
</html>"""


def create_app() -> FastAPI:
    app = FastAPI(title="shortlistd", version="1.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _ctx():
        cfg = load_config()
        db = JobDatabase(cfg.data_dir / "shortlistd.db")
        return cfg, db

    @app.get("/", response_class=HTMLResponse)
    def index():
        return DASHBOARD_HTML

    @app.get("/api/status")
    def status():
        cfg, db = _ctx()
        return {
            "using_example_profile": cfg.using_example_profile,
            "llm_provider": LLMRouter().active_provider(),
            "total_jobs": len(db.list_jobs(min_score=0.0, limit=5000)),
            "runs": db.latest_runs(5),
        }

    @app.get("/api/jobs")
    def list_jobs(min_score: float = 0.0, status: str = "all", track: str = "all"):
        _, db = _ctx()
        return {"jobs": db.list_jobs(min_score=min_score, status=status, track=track)}

    @app.post("/api/run")
    def trigger_run():
        cfg, _ = _ctx()
        return run_pipeline(cfg)

    @app.post("/api/ingest")
    def ingest_drop(payload: IngestPayload):
        cfg, db = _ctx()
        recs = parse_manual_or_whatsapp_text(
            payload.text,
            source_label=payload.source_label,
            company_override=payload.company,
            title_override=payload.title,
        )
        return process_records(recs, cfg, db, llm=LLMRouter(), auto_tailor=True, min_store_score=0.0)

    @app.patch("/api/jobs/{job_id}/status")
    def update_job_status(job_id: str, payload: StatusPayload):
        _, db = _ctx()
        if not db.get_job(job_id):
            raise HTTPException(status_code=404, detail="Job not found")
        db.update_status(job_id, payload.status)
        return {"ok": True}

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str):
        _, db = _ctx()
        db.delete_job(job_id)
        return {"ok": True}

    @app.post("/api/jobs/{job_id}/tailor")
    def tailor_single_job(job_id: str):
        cfg, db = _ctx()
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        router = LLMRouter()
        pdf_p, docx_p = generate_tailored_resume(
            cfg.master_resume, cfg.targeting, job, cfg.output_dir / "resumes", llm=router
        )
        db.save_tailored_paths(job_id, pdf_p, docx_p)
        drafts = generate_outreach_drafts(job, cfg.master_resume, cfg.sources, llm=router)
        auto_gmail = bool((cfg.sources.get("outreach") or {}).get("auto_create_gmail_drafts", False))
        already_saved = db.has_gmail_saved_draft(job_id)
        for dr in drafts:
            saved = False
            if auto_gmail and not already_saved and dr["channel"] == "cold_email" and dr["recipient"]:
                saved, _ = save_gmail_draft(dr["recipient"], dr["subject"], dr["body"], pdf_p)
                if saved:
                    already_saved = True
            db.add_outreach_draft(job_id, dr["channel"], dr["recipient"], dr["subject"], dr["body"], gmail_saved=saved)
        return {"pdf": pdf_p, "docx": docx_p, "drafts_created": len(drafts)}

    @app.get("/api/jobs/{job_id}/pdf")
    def download_pdf(job_id: str):
        _, db = _ctx()
        job = db.get_job(job_id)
        if not job or not job.get("tailored_pdf") or not Path(job["tailored_pdf"]).exists():
            raise HTTPException(status_code=404, detail="Tailored PDF not found")
        return FileResponse(job["tailored_pdf"], media_type="application/pdf", filename=Path(job["tailored_pdf"]).name)

    @app.get("/api/jobs/{job_id}/drafts")
    def get_job_drafts(job_id: str):
        cfg, db = _ctx()
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        drafts = db.get_drafts(job_id)
        if not drafts:
            drafts = generate_outreach_drafts(job, cfg.master_resume, cfg.sources, llm=LLMRouter())
            for dr in drafts:
                db.add_outreach_draft(job_id, dr["channel"], dr["recipient"], dr["subject"], dr["body"], gmail_saved=False)
        return {
            "company": job["company"],
            "title": job["title"],
            "drafts": drafts,
            "gmail_already_saved": db.has_gmail_saved_draft(job_id),
        }

    @app.post("/api/jobs/{job_id}/save-gmail-draft")
    def save_single_gmail_draft(job_id: str, payload: SaveDraftPayload):
        cfg, db = _ctx()
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        if db.has_gmail_saved_draft(job_id):
            return {"ok": True, "already_saved": True, "detail": "Already saved to Gmail Drafts (deduplicated)."}

        drafts = db.get_drafts(job_id)
        if not drafts:
            drafts = generate_outreach_drafts(job, cfg.master_resume, cfg.sources, llm=LLMRouter())
            for dr in drafts:
                db.add_outreach_draft(job_id, dr["channel"], dr["recipient"], dr["subject"], dr["body"], gmail_saved=False)

        cold = next((d for d in drafts if d["channel"] == "cold_email"), drafts[0])
        to_addr = payload.recipient.strip() or cold.get("recipient", "")
        subj = payload.subject.strip() or cold["subject"]
        body = payload.body.strip() or cold["body"]

        ok, detail = save_gmail_draft(to_addr, subj, body, job.get("tailored_pdf", ""))
        if ok:
            db.mark_job_gmail_saved(job_id, to_addr)
        return {"ok": ok, "already_saved": False, "detail": detail}

    @app.post("/api/drafts/save-all")
    def save_all_gmail_drafts():
        cfg, db = _ctx()
        min_tailor = float((cfg.targeting.get("scoring") or {}).get("min_tailor_score", 7.0))
        jobs = db.list_jobs(min_score=min_tailor, limit=500)
        saved_count = 0
        already_count = 0
        failed_count = 0
        err_sample = ""

        for job in jobs:
            jid = job["id"]
            if db.has_gmail_saved_draft(jid):
                already_count += 1
                continue

            drafts = db.get_drafts(jid)
            if not drafts:
                drafts = generate_outreach_drafts(job, cfg.master_resume, cfg.sources, llm=LLMRouter())
                for dr in drafts:
                    db.add_outreach_draft(jid, dr["channel"], dr["recipient"], dr["subject"], dr["body"], gmail_saved=False)

            cold = next((d for d in drafts if d["channel"] == "cold_email"), drafts[0])
            ok, detail = save_gmail_draft(
                cold.get("recipient", ""), cold["subject"], cold["body"], job.get("tailored_pdf", "")
            )
            if ok:
                db.mark_job_gmail_saved(jid)
                saved_count += 1
            else:
                failed_count += 1
                if not err_sample:
                    err_sample = detail

        return {
            "saved": saved_count,
            "already_saved": already_count,
            "failed": failed_count,
            "error_sample": err_sample,
        }

    @app.post("/api/answer-questions")
    def solve_questions(payload: QuestionPayload):
        cfg, _ = _ctx()
        answers = answer_questions(payload.questions, cfg.qa_bank, cfg.master_resume, payload.job_context, llm=LLMRouter())
        return {"answers": answers}

    @app.get("/api/export/csv")
    def export_csv():
        cfg, db = _ctx()
        csv_path = db.export_csv(cfg.output_dir / "jobs_tracker.csv")
        return FileResponse(str(csv_path), media_type="text/csv", filename="shortlistd_jobs_tracker.csv")

    return app
