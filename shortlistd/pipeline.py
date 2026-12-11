from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple

from shortlistd.config import AppConfig, load_config
from shortlistd.db import JobDatabase, canonical_job_id, utc_now_iso
from shortlistd.llm import LLMRouter
from shortlistd.outreach import generate_outreach_drafts, save_gmail_draft
from shortlistd.scoring import ScoreBreakdown, score_job
from shortlistd.scrapers.apify_adapter import fetch_apify_jobs
from shortlistd.scrapers.ats import fetch_all_ats
from shortlistd.scrapers.base import JobRecord
from shortlistd.scrapers.boards import fetch_all_boards
from shortlistd.scrapers.gmail_alerts import fetch_gmail_alerts
from shortlistd.scrapers.inbox import scan_inbox_folder
from shortlistd.tailor import generate_tailored_resume


def process_records(
    records: List[JobRecord],
    cfg: AppConfig,
    db: JobDatabase,
    llm: LLMRouter | None = None,
    auto_tailor: bool = True,
    min_store_score: float = 0.0,
) -> Dict[str, Any]:
    """Score ALL fetched records first, filter low-fit noise, store, and tailor top matches."""
    router = llm or LLMRouter()
    resumes_dir = cfg.output_dir / "resumes"
    auto_gmail = bool((cfg.sources.get("outreach") or {}).get("auto_create_gmail_drafts", False))
    max_tailor = int((cfg.targeting.get("scoring") or {}).get("max_tailor_per_run", 15))

    # 1. Score every single fetched record before filtering or slicing
    scored: List[Tuple[Dict[str, Any], ScoreBreakdown, str]] = []
    source_counts: Counter = Counter()
    for rec in records:
        d = rec.to_dict()
        source_counts[d["source"]] += 1
        jid = canonical_job_id(d["url"], d["company"], d["title"])
        sb = score_job(
            title=d["title"],
            company=d["company"],
            location=d["location"],
            description=d["description"],
            targeting=cfg.targeting,
            work_mode_hint=d.get("work_mode", "unknown"),
        )
        d.update(
            {
                "id": jid,
                "matched_track": sb.matched_track,
                "work_mode": sb.work_mode,
                "location_tier": sb.location_tier,
                "fit_score": sb.score,
                "score_reasons": sb.reasons,
                "eligible_for_tailor": sb.eligible_for_tailor,
            }
        )
        scored.append((d, sb, jid))

    # Sort highest fit score first so tailoring prioritizes best roles
    scored.sort(key=lambda x: -x[1].score)

    new_count = 0
    stored_count = 0
    skipped_low = 0
    tailored_count = 0
    processed_ids: List[str] = []

    for d, sb, jid in scored:
        if sb.score < min_store_score:
            skipped_low += 1
            continue

        is_new = db.upsert_job(d)
        stored_count += 1
        if is_new:
            new_count += 1
        processed_ids.append(jid)

        existing = db.get_job(jid) or d
        if auto_tailor and sb.eligible_for_tailor and not existing.get("tailored_pdf") and tailored_count < max_tailor:
            pdf_p, docx_p = generate_tailored_resume(
                master_resume=cfg.master_resume,
                targeting=cfg.targeting,
                job=existing,
                out_dir=resumes_dir,
                llm=router,
            )
            db.save_tailored_paths(jid, pdf_p, docx_p)
            tailored_count += 1

            drafts = generate_outreach_drafts(existing, cfg.master_resume, cfg.sources, llm=router)
            already_saved = db.has_gmail_saved_draft(jid)
            for dr in drafts:
                saved_gmail = False
                if auto_gmail and not already_saved and dr["channel"] == "cold_email" and dr["recipient"]:
                    saved_gmail, _ = save_gmail_draft(dr["recipient"], dr["subject"], dr["body"], pdf_p)
                    if saved_gmail:
                        already_saved = True
                db.add_outreach_draft(
                    jid, dr["channel"], dr["recipient"], dr["subject"], dr["body"], gmail_saved=saved_gmail
                )

    return {
        "fetched": len(records),
        "stored": stored_count,
        "skipped_low_score": skipped_low,
        "new": new_count,
        "tailored": tailored_count,
        "sources_summary": dict(source_counts),
        "processed_ids": processed_ids,
        "llm_provider": router.active_provider(),
    }


def write_daily_digest(cfg: AppConfig, db: JobDatabase) -> Path:
    top_jobs = db.list_jobs(min_score=6.5, limit=50)
    digest_path = cfg.output_dir / "daily_digest.md"
    lines = [
        f"# shortlistd Digest ({utc_now_iso()})",
        "",
        f"Total jobs in DB: **{len(db.list_jobs(min_score=0.0, limit=5000))}** | Showing `≥ 6.5/10` ({len(top_jobs)} roles):",
        "",
        "| Score | Company | Role | Track | Mode | Tier | Tailored CV | Link |",
        "|---:|---|---|---|---|---|---|---|",
    ]
    for j in top_jobs:
        cv = Path(j["tailored_pdf"]).name if j.get("tailored_pdf") else "—"
        lines.append(
            f"| {j['fit_score']:.1f} | {j['company']} | {j['title']} | {j['matched_track']} | "
            f"{j['work_mode']} | {j['location_tier']} | {cv} | [Apply]({j['url']}) |"
        )
    digest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return digest_path


def run_pipeline(cfg: AppConfig | None = None) -> Dict[str, Any]:
    app_cfg = cfg or load_config()
    db = JobDatabase(app_cfg.data_dir / "shortlistd.db")
    llm = LLMRouter()
    started = utc_now_iso()

    records: List[JobRecord] = []
    records.extend(fetch_all_ats(app_cfg.sources))
    records.extend(fetch_all_boards(app_cfg.sources))
    records.extend(fetch_gmail_alerts(app_cfg.sources))
    records.extend(fetch_apify_jobs(app_cfg.sources))
    records.extend(scan_inbox_folder(app_cfg.root / "inbox"))

    min_store = float((app_cfg.targeting.get("scoring") or {}).get("min_store_score", 5.0))
    summary = process_records(records, app_cfg, db, llm=llm, auto_tailor=True, min_store_score=min_store)
    db.record_run(started, summary["fetched"], summary["new"], summary["tailored"], summary["llm_provider"])
    db.export_csv(app_cfg.output_dir / "jobs_tracker.csv")
    write_daily_digest(app_cfg, db)
    return summary
