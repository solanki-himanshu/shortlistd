from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

import uvicorn

from shortlistd.config import find_repo_root, load_config
from shortlistd.db import JobDatabase
from shortlistd.llm import LLMRouter
from shortlistd.pipeline import process_records, run_pipeline
from shortlistd.scrapers.inbox import parse_manual_or_whatsapp_text
from shortlistd.tailor import generate_tailored_resume


def cmd_init(root: Path) -> None:
    profile_dir = root / "profile"
    example_dir = root / "profile.example"
    profile_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    for f in example_dir.glob("*.yaml"):
        dest = profile_dir / f.name
        if not dest.exists():
            shutil.copy2(f, dest)
            copied.append(f.name)
    env_dest = root / ".env"
    if not env_dest.exists() and (root / ".env.example").exists():
        shutil.copy2(root / ".env.example", env_dest)
        copied.append(".env")
    print(f"Initialized profile/ in {root}. Created: {copied or 'already present'}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="shortlistd", description="Local-first, $0 job search autopilot")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Copy profile.example/ and .env.example into gitignored profile/ and .env")
    sub.add_parser("run", help="Run scrapers, score jobs, auto-tailor >=7/10 resumes, and draft outreach")
    sub.add_parser("status", help="Show active profile, LLM provider, and DB counts")
    sub.add_parser("export-csv", help="Export SQLite job tracker to output/jobs_tracker.csv")

    p_tailor = sub.add_parser("tailor", help="Tailor a 1-page resume for a pasted JD file or text")
    p_tailor.add_argument("--company", required=True)
    p_tailor.add_argument("--title", required=True)
    p_tailor.add_argument("--jd-file", required=True)

    p_ing = sub.add_parser("ingest-text", help="Ingest a manual JD or WhatsApp export .txt file")
    p_ing.add_argument("--file", required=True)

    p_srv = sub.add_parser("serve", help="Launch local FastAPI dashboard")
    p_srv.add_argument("--host", default=os.getenv("SHORTLISTD_HOST", "127.0.0.1"))
    p_srv.add_argument("--port", type=int, default=int(os.getenv("SHORTLISTD_PORT", "8000")))

    args = parser.parse_args()
    root = find_repo_root()

    if args.command == "init":
        cmd_init(root)
        return

    cfg = load_config(root)
    db = JobDatabase(cfg.data_dir / "shortlistd.db")

    if args.command == "status":
        print(f"Profile dir: {cfg.profile_dir} (example={cfg.using_example_profile})")
        print(f"Active LLM provider: {LLMRouter().active_provider()}")
        print(f"Tracked jobs in DB: {len(db.list_jobs(min_score=0.0, limit=5000))}")
    elif args.command == "run":
        res = run_pipeline(cfg)
        print("Pipeline summary:", res)
    elif args.command == "export-csv":
        p = db.export_csv(cfg.output_dir / "jobs_tracker.csv")
        print(f"Exported CSV: {p}")
    elif args.command == "tailor":
        jd_text = Path(args.jd_file).read_text(encoding="utf-8")
        pdf_p, docx_p = generate_tailored_resume(
            cfg.master_resume,
            cfg.targeting,
            {"company": args.company, "title": args.title, "description": jd_text, "matched_track": ""},
            cfg.output_dir / "resumes",
            llm=LLMRouter(),
        )
        print(f"Generated 1-page resume -> PDF: {pdf_p} | DOCX: {docx_p}")
    elif args.command == "ingest-text":
        raw = Path(args.file).read_text(encoding="utf-8")
        recs = parse_manual_or_whatsapp_text(raw, source_label=f"file:{Path(args.file).name}")
        print("Ingested:", process_records(recs, cfg, db, llm=LLMRouter(), auto_tailor=True))
    elif args.command == "serve":
        from shortlistd.web import create_app
        uvicorn.run(create_app(), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
