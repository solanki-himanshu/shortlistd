from __future__ import annotations

import imaplib
import os
import time
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

from shortlistd.llm import LLMRouter


def generate_outreach_drafts(
    job: Dict[str, Any],
    master_resume: Dict[str, Any],
    sources_cfg: Dict[str, Any],
    llm: Optional[LLMRouter] = None,
) -> List[Dict[str, str]]:
    """Generate warm referral DM, LinkedIn recruiter DM, and cold email drafts."""
    outreach_cfg = sources_cfg.get("outreach") or {}
    header = master_resume.get("header") or {}
    sender_name = outreach_cfg.get("sender_name") or header.get("name", "Candidate")
    signature = outreach_cfg.get("signature") or sender_name

    company = job.get("company", "your company")
    title = job.get("title", "this role")
    url = job.get("url", "")
    hr_emails = job.get("hr_emails") or []
    recipient_email = hr_emails[0] if hr_emails else ""

    # Pull top 2 highlights from master_resume dynamically
    highlights: List[str] = []
    for exp in (master_resume.get("experience") or [])[:2]:
        bullets = exp.get("bullets") or []
        if bullets:
            highlights.append(f"{exp.get('role')} at {exp.get('company')}: {bullets[0].get('text', '')[:140]}")
    highlight_str = " | ".join(highlights)

    router = llm or LLMRouter()
    cold_body = ""
    if router.active_provider() != "deterministic":
        prompt = (
            f"Write a crisp <120-word cold application email to a hiring manager/recruiter at {company} for '{title}'.\n"
            f"Lead with direct relevant value, avoid fluff, and close with a frictionless ask.\n"
            f"Candidate highlights: {highlight_str}\n"
            f"Sign off as:\n{signature}"
        )
        res = router.complete(prompt, system="Concise, high-conversion job outreach writer.")
        if res.text:
            cold_body = res.text

    if not cold_body:
        cold_body = (
            f"Hi Team {company},\n\n"
            f"I saw the {title} opening ({url}) and wanted to reach out directly. "
            f"Across my recent work ({highlight_str}), I have driven measurable impact in similar scope.\n\n"
            f"I've attached my tailored 1-page resume—would love a quick 10-minute chat if there's a fit.\n\n"
            f"{signature}"
        )

    warm_referral_dm = (
        f"Hey [Connection Name], I saw you're connected with the hiring team at {company}. "
        f"I'm very interested in the {title} role they opened ({url}). "
        f"Would you be open to forwarding a quick intro email? I already have a short blurb and tailored 1-page CV ready so it's zero lift for you."
    )

    recruiter_dm = (
        f"Hi [Recruiter Name], I came across the {title} opening at {company} and applied with a tailored resume. "
        f"Given my background ({highlights[0] if highlights else 'aligned experience'}), I'd love to connect and share how I can add immediate value."
    )

    return [
        {
            "channel": "cold_email",
            "recipient": recipient_email,
            "subject": f"Application: {title} at {company} — {sender_name}",
            "body": cold_body,
        },
        {
            "channel": "warm_referral_dm",
            "recipient": "2nd-degree LinkedIn connection",
            "subject": f"Warm Referral Ask — {title} @ {company}",
            "body": warm_referral_dm,
        },
        {
            "channel": "recruiter_linkedin_dm",
            "recipient": "Recruiter / Hiring Manager",
            "subject": f"LinkedIn DM — {title} @ {company}",
            "body": recruiter_dm,
        },
    ]


def save_gmail_draft(to_addr: str, subject: str, body: str, attachment_path: str = "") -> tuple[bool, str]:
    """Save an email draft directly to Gmail Drafts via IMAP App Password. Returns (ok, detail)."""
    gmail_addr = os.getenv("GMAIL_ADDRESS", "").strip()
    app_pw = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_addr or not app_pw:
        return False, "Missing GMAIL_ADDRESS or GMAIL_APP_PASSWORD in .env"

    msg = EmailMessage()
    msg["From"] = gmail_addr
    if to_addr:
        msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)

    if attachment_path and os.path.exists(attachment_path):
        with open(attachment_path, "rb") as f:
            data = f.read()
        msg.add_attachment(
            data,
            maintype="application",
            subtype="pdf",
            filename=os.path.basename(attachment_path),
        )

    try:
        with imaplib.IMAP4_SSL("imap.gmail.com") as imap:
            imap.login(gmail_addr, app_pw)
            imap.append('"[Gmail]/Drafts"', "", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        return True, "Saved to Gmail Drafts"
    except Exception as exc:
        return False, str(exc)
