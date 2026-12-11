from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfReader

from shortlistd.config import load_config
from shortlistd.db import JobDatabase
from shortlistd.llm import LLMRouter
from shortlistd.pipeline import process_records
from shortlistd.qa_helper import answer_questions
from shortlistd.scoring import score_job
from shortlistd.scrapers.inbox import parse_manual_or_whatsapp_text
from shortlistd.tailor import generate_tailored_resume
from shortlistd.web import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_scoring_location_tiers_and_onsite_threshold(monkeypatch):
    monkeypatch.setenv("SHORTLISTD_DISABLE_LLM", "1")
    cfg = load_config(REPO_ROOT)

    # Bangalore should be Tier 1; Onsite >= 7/10 should be eligible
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

    # Hyderabad should be Tier 2; Mumbai should be Tier 3
    s_hyd = score_job("Product Manager", "X", "Hyderabad", "PRD, roadmap, SQL, growth, funnel", cfg.targeting)
    s_bom = score_job("Product Manager", "X", "Mumbai", "PRD, roadmap, SQL, growth, funnel", cfg.targeting)
    assert s_hyd.location_tier == "Tier 2"
    assert s_bom.location_tier == "Tier 3"

    # Example profile works cleanly too
    ex_cfg = load_config(REPO_ROOT)
    assert LLMRouter().active_provider() == "deterministic"
    assert ex_cfg.master_resume.get("header")


def test_tailor_generates_strict_one_page_pdf(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SHORTLISTD_DISABLE_LLM", "1")
    cfg = load_config(REPO_ROOT)
    job = {
        "company": "Razorpay",
        "title": "Product Manager",
        "description": "PRD, Figma, SQL, user research, conversion funnel, growth, 0-to-1 product roadmap, B2B",
        "matched_track": "Product Management & Growth PM",
    }
    pdf_path, docx_path = generate_tailored_resume(
        cfg.master_resume, cfg.targeting, job, tmp_path, llm=LLMRouter()
    )
    assert Path(docx_path).exists()
    assert Path(pdf_path).exists()
    assert len(PdfReader(pdf_path).pages) == 1


def test_whatsapp_and_manual_drop_and_qa_helper(monkeypatch):
    monkeypatch.setenv("SHORTLISTD_DISABLE_LLM", "1")
    wa_sample = (
        "12/09/26, 10:15 - Rahul: Hiring Strategy Manager at Zepto (Remote/Bangalore) "
        "Apply: https://boards.greenhouse.io/zepto/jobs/12345 or email hr@zepto.example\n"
        "12/09/26, 10:16 - Priya: Good morning everyone!"
    )
    recs = parse_manual_or_whatsapp_text(wa_sample, source_label="whatsapp")
    assert len(recs) == 1
    assert "hr@zepto.example" in recs[0].hr_emails
    assert recs[0].url == "https://boards.greenhouse.io/zepto/jobs/12345"

    cfg = load_config(REPO_ROOT)
    ans = answer_questions(
        ["What is your notice period?", "Explain your 2026 gap after Hisense"],
        cfg.qa_bank,
        cfg.master_resume,
        llm=LLMRouter(),
    )
    assert len(ans) == 2
    assert "0–15 days" in ans[0]["answer"]
    assert "OddGeometry" in ans[1]["answer"]


def test_fastapi_dashboard_and_api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SHORTLISTD_DISABLE_LLM", "1")
    app = create_app()
    client = TestClient(app)

    assert client.get("/").status_code == 200
    st = client.get("/api/status")
    assert st.status_code == 200
    assert st.json()["llm_provider"] == "deterministic"

    qa = client.post("/api/answer-questions", json={"questions": ["What is your notice period?"]})
    assert qa.status_code == 200
    assert qa.json()["answers"][0]["source"].startswith("qa_bank:")

    csv_resp = client.get("/api/export/csv")
    assert csv_resp.status_code == 200
    assert "company,title" in csv_resp.text
