# shortlistd

**Local-first, `$0` job search autopilot** — scrapes public ATS boards & job-alert emails hourly, scores fit against your custom YAML profile, tailors **1-page ATS resumes** (`.docx` + `.pdf`) from your full bullet bank, and auto-drafts personalized recruiter outreach in Gmail.

> **Zero Ban Risk & 100% Universal**: Nothing is hardcoded to any person or role. Your resume, target tracks, location tiers, and credentials live inside a `.gitignore`'d `profile/` folder and `.env`. Logged-in portals (LinkedIn, Naukri, IIMJobs, Cutshort) are ingested safely via **saved email alerts (Gmail IMAP)** or an optional **Apify** public search adapter—never headless login bots.

---

## Key Features

- **Config-Driven Universality (`profile/`)**: Works for any career path (Software, Product, Strategy, Design, Finance, Ops) via 4 YAML files (`master_resume.yaml`, `targeting.yaml`, `qa_bank.yaml`, `sources.yaml`).
- **Zero-Ban Multi-Source Discovery**:
  - Public ATS JSON boards (**Greenhouse**, **Lever**, **Ashby**)
  - Public remote job APIs (**Remotive**, **Arbeitnow**)
  - **Gmail IMAP Job Alerts** (reads saved email alerts from Naukri, IIMJobs, LinkedIn, Cutshort, Instahyre)
  - **Optional Apify Adapter** (`curious_coder/linkedin-jobs-scraper`, ~2,500 jobs/mo within Apify's `$5/mo` free tier)
  - **Manual / WhatsApp Text Drop Inbox** (paste JDs or WhatsApp group exports to extract roles + HR emails)
- **3-Tier `$0` LLM Fallback (Never Breaks Without Ollama)**:
  1. **Local Ollama** (auto-detected if running on `localhost:11434`, `$0` offline)
  2. **Free Cloud API** (Gemini API free tier, NVIDIA NIM `build.nvidia.com`, or OpenRouter if key is set in `.env`, `$0`)
  3. **Zero-LLM Deterministic Mode** (TF-IDF/keyword ATS scoring, tag-based 1-page resume trimming, template outreach — always works with zero external AI)
- **Auto 1-Page Resume Tailoring (`≥ 7/10`)**: Trims your multi-page master bullet bank into a crisp **1-page `.docx` + `.pdf`** tailored to each JD's top keywords.
- **Outreach & Gmail Drafts**: Generates warm-referral DMs, LinkedIn recruiter messages, and cold emails, with optional auto-save into your **Gmail Drafts** folder via IMAP App Password.
- **Local Web Dashboard + Screening Q&A Helper**: FastAPI + SQLite + 1-click CSV export (`http://127.0.0.1:8000`) with a Screening Q&A API (`/api/answer-questions`) ready for the v1.1 Chrome Extension.

---

## Quick Start

```bash
git clone https://github.com/solanki-himanshu/shortlistd.git
cd shortlistd
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 1. Initialize your private profile/ and .env (both gitignored)
python3 -m shortlistd.cli init

# 2. Edit profile/master_resume.yaml, profile/targeting.yaml, profile/sources.yaml, and .env
# 3. Run discovery + scoring + 1-page resume tailoring + outreach drafting
python3 -m shortlistd.cli run

# 4. Launch the local dashboard at http://127.0.0.1:8000
python3 -m shortlistd.cli serve
```

---

## 3-Tier `$0` LLM Fallback Matrix

| Feature | With Local Ollama or Free Cloud API | Zero-LLM Fallback (No Ollama / No Key) |
|---|---|---|
| Hourly ATS, Board & Email Scraping | Full | Full |
| Location Tier & Work-Mode Filtering | Full | Full |
| Fit Scoring (`0–10`) | Keyword + Semantic Score | Deterministic Keyword / Skill Overlap Score |
| 1-Page Tailored `.docx` / `.pdf` | Tag-selected + LLM keyword polish | Tag-selected top bullets trimmed to 1 page |
| Recruiter & Referral Outreach | Personalized via JD + resume | Clean playbook templates populated from JD |
| Gmail Drafts & CSV Export | Full | Full |

---

## Hourly Scheduling (Mac / Linux / Windows)
- **macOS (`launchd`)**: Copy and edit `schedulers/macos_launchd.plist.example` into `~/Library/LaunchAgents/`.
- **Linux (`cron`)**: See `schedulers/linux_cron.example`.
- **Windows (Task Scheduler)**: See `schedulers/windows_task.ps1.example`.

---

## Roadmap
- **v1 (Current)**: Public ATS + Remote Boards + Gmail IMAP Job Alerts + Optional Apify + Manual/WhatsApp Inbox + 3-Tier LLM + 1-Page `.docx`/`.pdf` Tailor + Gmail Drafts + FastAPI Dashboard.
- **v1.1 (Planned)**: Telegram (`Telethon`) job-channel ingestion + Chrome Extension (`✨ Fill Form` autofill on LinkedIn/ATS screening modals via `/api/answer-questions`).
