from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfReader

from shortlistd.config import load_config
from shortlistd.db import JobDatabase
from shortlistd.llm import LLMRouter
from shortlistd.pipeline import process_records
from shortlistd.qa_helper import answer_questions
from shortlistd.scoring import score_job
from shortlistd.scrapers.base import JobRecord
from shortlistd.scrapers.inbox import parse_manual_or_whatsapp_text
from shortlistd.tailor import generate_tailored_resume
from shortlistd.web import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_scoring_location_tiers_and_onsite_threshold(monkeypatch):
    monkeypatch.setenv("SHORTLISTD_DISABLE_LLM", "1")
    cfg = load_config(REPO_ROOT)

    s_blr = score_job(
        title="Strategy Manager - Modern Trade",
        company="Acme Retail",
        location="Bangalore, India (5 days in-office)",
        description="Own INR P&L, GTM, pricing, category growth, SQL, Tableau, negotiation, ecommerce.",
        targeting=cfg.targeting,
    )
    assert s_blr.location_tier == "Tier 1"
    assert s_blr.score >= 7.0
    assert s_blr.eligible_for_tailor is True

    s_hyd = score_job("Product Manager", "X", "Hyderabad", "PRD, roadmap, SQL, growth, funnel", cfg.targeting)
    s_bom = score_job("Product Manager", "X", "Mumbai", "PRD, roadmap, SQL, growth, funnel", cfg.targeting)
    assert s_hyd.location_tier == "Tier 2"
    assert s_bom.location_tier == "Tier 3"


def test_manual_header_parsing_and_clean_pdf_filename(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SHORTLISTD_DISABLE_LLM", "1")
    raw = "🚀 We’re Hiring | Associate Product Manager (Full-Time) – NxtPe (Remote)\nBuild 0-1 fintech products, PRD, SQL, Figma."
    recs = parse_manual_or_whatsapp_text(raw)
    assert len(recs) == 1
    assert recs[0].company == "NxtPe"
    assert recs[0].title == "Associate Product Manager (Full-Time)"
    assert recs[0].location == "Remote"

    cfg = load_config(REPO_ROOT)
    pdf_path, docx_path = generate_tailored_resume(
        cfg.master_resume,
        cfg.targeting,
        {
            "company": recs[0].company,
            "title": recs[0].title,
            "description": recs[0].description,
            "matched_track": "Product Management & Growth PM",
        },
        tmp_path,
        llm=LLMRouter(),
    )
    assert Path(docx_path).exists()
    assert Path(pdf_path).exists()
    assert Path(pdf_path).name == "Himanshu_Solanki_NxtPe_Associate_Product_Manager_Full_Time.pdf"
    assert len(PdfReader(pdf_path).pages) == 1


def test_pipeline_scores_all_sources_without_premature_slice(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SHORTLISTD_DISABLE_LLM", "1")
    cfg = load_config(REPO_ROOT)
    db = JobDatabase(tmp_path / "test.db")

    # Put 120 low-fit noise jobs first, followed by 1 great job at index 120
    recs = [
        JobRecord(title="SOX Compliance Analyst", company="NoiseCo", url=f"https://ex.com/{i}", source="noise")
        for i in range(120)
    ]
    recs.append(
        JobRecord(
            title="Strategy Manager",
            company="DreamCo",
            url="https://ex.com/dream",
            source="ashby:dream",
            location="Remote",
            description="Own P&L, GTM, category growth, pricing, SQL, Tableau, negotiation, D2C.",
        )
    )
    res = process_records(recs, cfg, db, llm=LLMRouter(), auto_tailor=False, min_store_score=5.0)
    assert res["fetched"] == 121
    assert res["stored"] == 1
    assert res["skipped_low_score"] == 120
    assert db.list_jobs(min_score=7.0)[0]["company"] == "DreamCo"


def test_whatsapp_and_qa_helper_difficult_project(monkeypatch):
    monkeypatch.setenv("SHORTLISTD_DISABLE_LLM", "1")
    wa_sample = (
        "12/09/26, 10:15 - Rahul: Hiring Strategy Manager at Zepto (Remote/Bangalore) "
        "Apply: https://boards.greenhouse.io/zepto/jobs/12345 or email hr@zepto.example\n"
        "12/09/26, 10:16 - Priya: Good morning everyone!"
    )
    recs = parse_manual_or_whatsapp_text(wa_sample, source_label="whatsapp")
    assert len(recs) == 1
    assert "hr@zepto.example" in recs[0].hr_emails

    cfg = load_config(REPO_ROOT)
    ans = answer_questions(
        ["What is your notice period?", "explain your most difficult project", "tell me about a technical system you automated"],
        cfg.qa_bank,
        cfg.master_resume,
        llm=LLMRouter(),
    )
    assert "0–15 days" in ans[0]["answer"]
    assert "Hisense" in ans[1]["answer"] or "₹15 Cr" in ans[1]["answer"]
    # Even an unmapped question falls back to resume_match instead of a generic availability line
    assert ans[2]["source"] == "resume_match"
    assert "Immediate joiner" not in ans[2]["answer"]


def test_fastapi_dashboard_and_api(monkeypatch):
    monkeypatch.setenv("SHORTLISTD_DISABLE_LLM", "1")
    app = create_app()
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/api/status").status_code == 200
    qa = client.post("/api/answer-questions", json={"questions": ["explain your most difficult project"]})
    assert qa.status_code == 200
    assert "Hisense" in qa.json()["answers"][0]["answer"]
    assert client.get("/api/export/csv").status_code == 200


def test_inbox_folder_scanner_and_gmail_dedup(tmp_path: Path, monkeypatch):
    import json
    from shortlistd.scrapers.inbox import scan_inbox_folder

    inbox_dir = tmp_path / "inbox"
    inbox_dir.mkdir()
    wa_file = inbox_dir / "jobs_chat.txt"
    wa_file.write_text(
        "12/11/26, 09:00 - Amit: Hiring Category Manager at Zepto https://zepto.com/jobs/99 hr@zepto.example\n",
        encoding="utf-8",
    )
    recs = scan_inbox_folder(inbox_dir)
    assert len(recs) == 1
    assert not wa_file.exists()
    assert (inbox_dir / "processed" / "jobs_chat.txt").exists()

    # Gmail draft deduplication in SQLite
    db = JobDatabase(tmp_path / "dedup.db")
    db.upsert_job({"id": "j1", "title": "PM", "company": "Acme", "url": "https://acme.test/1", "source": "test", "fit_score": 8.0})
    db.add_outreach_draft("j1", "cold_email", "hr@acme.test", "Subj", "Body", gmail_saved=False)
    assert db.has_gmail_saved_draft("j1") is False
    db.mark_job_gmail_saved("j1", "hr@acme.test")
    assert db.has_gmail_saved_draft("j1") is True

    # Validate Chrome Extension manifest.json
    manifest = json.loads((REPO_ROOT / "chrome-extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert "content_scripts" in manifest
