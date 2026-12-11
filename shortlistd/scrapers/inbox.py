from __future__ import annotations

import re
from typing import List

from shortlistd.scrapers.base import JobRecord, extract_emails, extract_urls

WA_LINE_RE = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4},?\s+\d{1,2}:\d{2}.*?-\s+[^:]+:\s*(.*)$")


def parse_manual_or_whatsapp_text(raw_text: str, source_label: str = "manual_drop") -> List[JobRecord]:
    """Parse pasted JD text, job URLs, or WhatsApp group export messages into JobRecords."""
    text = (raw_text or "").strip()
    if not text:
        return []

    # Split WhatsApp multi-message exports if timestamps are detected; otherwise treat as 1 block
    lines = text.splitlines()
    blocks: List[str] = []
    cur: List[str] = []
    wa_detected = any(WA_LINE_RE.match(ln) for ln in lines[:10])

    if wa_detected:
        for ln in lines:
            m = WA_LINE_RE.match(ln)
            if m:
                if cur:
                    blocks.append("\n".join(cur))
                cur = [m.group(1)]
            else:
                cur.append(ln)
        if cur:
            blocks.append("\n".join(cur))
    else:
        blocks = [text]

    records: List[JobRecord] = []
    for idx, blk in enumerate(blocks):
        urls = extract_urls(blk)
        emails = extract_emails(blk)
        if wa_detected and not urls and not emails and not any(
            k in blk.lower() for k in ["hiring", "opening", "apply", "role", "manager", "engineer", "resume"]
        ):
            continue

        first_line = next((ln.strip() for ln in blk.splitlines() if ln.strip()), "Dropped Opportunity")
        title = first_line[:110]
        company = "Direct / Group Share"
        m_at = re.search(r"(?:at|@)\s+([A-Z][A-Za-z0-9&\.\- ]{1,35})", first_line)
        if m_at:
            company = m_at.group(1).strip()

        url = urls[0] if urls else f"manual://{source_label}/{abs(hash(blk)) % 10**10}"
        records.append(
            JobRecord(
                title=title,
                company=company,
                url=url,
                source=source_label,
                location="Remote" if "remote" in blk.lower() else "",
                description=blk,
                hr_emails=emails,
            )
        )
    return records
