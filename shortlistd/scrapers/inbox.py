from __future__ import annotations

import re
from typing import List, Optional, Tuple

from shortlistd.scrapers.base import JobRecord, extract_emails, extract_urls

WA_LINE_RE = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4},?\s+\d{1,2}:\d{2}.*?-\s+[^:]+:\s*(.*)$")
HIRING_PREFIX_RE = re.compile(
    r"^(?:[\W_]*?(?:we['’]?re\s+hiring|we\s+are\s+hiring|hiring\s+now|hiring|job\s+opening|open\s+role|role|position)\s*[:|\-–—]?\s*)+",
    re.IGNORECASE,
)
TRAILING_LOC_RE = re.compile(
    r"\s*\((remote|hybrid|on-?site|onsite|bangalore|bengaluru|noida|gurgaon|gurugram|delhi\s*ncr|pune|mumbai|hyderabad|chandigarh|dehradun|goa|india|global)\)\s*$",
    re.IGNORECASE,
)


def _strip_emojis(text: str) -> str:
    return re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]", "", text).strip()


def _parse_header(first_line: str, body: str) -> Tuple[str, str, str]:
    """Extract clean (title, company, location) from messy LinkedIn/WhatsApp job post text."""
    cleaned = _strip_emojis(first_line)
    cleaned = HIRING_PREFIX_RE.sub("", cleaned).strip(" |:-–—")

    location = ""
    loc_m = TRAILING_LOC_RE.search(cleaned)
    if loc_m:
        location = loc_m.group(1).strip()
        cleaned = cleaned[: loc_m.start()].strip()

    # Check explicit "Company:" / "Role:" lines in body
    company = ""
    title = cleaned
    m_comp = re.search(r"(?im)^(?:company|organization|org)\s*[:\-]\s*(.+)$", body)
    m_role = re.search(r"(?im)^(?:role|title|position)\s*[:\-]\s*(.+)$", body)
    if m_comp:
        company = _strip_emojis(m_comp.group(1)).strip()[:50]
    if m_role:
        title = _strip_emojis(m_role.group(1)).strip()[:110]

    # Split "Role – Company" / "Role — Company" / "Role | Company" / "Role - Company"
    if not company:
        for sep in [" – ", " — ", " | ", " - "]:
            if sep in cleaned:
                parts = [p.strip() for p in cleaned.split(sep) if p.strip()]
                if len(parts) >= 2:
                    # Pick the last segment as company if it's short (<= 4 words)
                    if len(parts[-1].split()) <= 4:
                        company = parts[-1][:50]
                        title = " ".join(parts[:-1])[:110]
                        break

    if not company:
        m_at = re.search(r"(?:\bat\b|@)\s+([A-Z][A-Za-z0-9&\.\- ]{1,35})", cleaned)
        if m_at:
            company = m_at.group(1).strip()
            title = cleaned[: m_at.start()].strip(" ,:-–—") or cleaned

    if not location:
        if "remote" in body[:500].lower():
            location = "Remote"
        elif "hybrid" in body[:500].lower():
            location = "Hybrid"

    return (title[:110] or "Target Role", company or "Unknown Company", location)


def parse_manual_or_whatsapp_text(
    raw_text: str,
    source_label: str = "manual_drop",
    company_override: Optional[str] = None,
    title_override: Optional[str] = None,
) -> List[JobRecord]:
    """Parse pasted JD text, job URLs, or WhatsApp group export messages into JobRecords."""
    text = (raw_text or "").strip()
    if not text:
        return []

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
    for blk in blocks:
        urls = extract_urls(blk)
        emails = extract_emails(blk)
        if wa_detected and not urls and not emails and not any(
            k in blk.lower() for k in ["hiring", "opening", "apply", "role", "manager", "engineer", "resume"]
        ):
            continue

        first_line = next((ln.strip() for ln in blk.splitlines() if ln.strip()), "Dropped Opportunity")
        parsed_title, parsed_company, parsed_loc = _parse_header(first_line, blk)

        title = (title_override or "").strip() or parsed_title
        company = (company_override or "").strip() or parsed_company
        url = urls[0] if urls else f"manual://{source_label}/{abs(hash(blk)) % 10**10}"
        records.append(
            JobRecord(
                title=title,
                company=company,
                url=url,
                source=source_label,
                location=parsed_loc,
                description=blk,
                hr_emails=emails,
            )
        )
    return records


def scan_inbox_folder(inbox_dir) -> List[JobRecord]:
    """Scan inbox/*.txt for WhatsApp chat exports or JD text drops and archive processed files."""
    from pathlib import Path
    import shutil

    p_dir = Path(inbox_dir)
    if not p_dir.exists():
        return []
    proc_dir = p_dir / "processed"
    proc_dir.mkdir(parents=True, exist_ok=True)

    all_recs: List[JobRecord] = []
    for txt_file in sorted(p_dir.glob("*.txt")):
        try:
            raw = txt_file.read_text(encoding="utf-8", errors="replace")
            recs = parse_manual_or_whatsapp_text(raw, source_label=f"inbox:{txt_file.name}")
            all_recs.extend(recs)
            shutil.move(str(txt_file), str(proc_dir / txt_file.name))
        except Exception:
            continue
    return all_recs
