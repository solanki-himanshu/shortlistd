from __future__ import annotations

import email
import imaplib
import os
from datetime import datetime, timedelta
from email.header import decode_header
from typing import Any, Dict, List

from bs4 import BeautifulSoup

from shortlistd.scrapers.base import JobRecord, extract_emails, extract_urls


def _decode_str(val: str) -> str:
    if not val:
        return ""
    parts = decode_header(val)
    out = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(chunk)
    return "".join(out)


def _extract_body_and_links(msg: email.message.Message) -> tuple[str, List[tuple[str, str]]]:
    text_parts: List[str] = []
    links: List[tuple[str, str]] = []
    for part in msg.walk():
        ctype = part.get_content_type()
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        decoded = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        if ctype == "text/html":
            soup = BeautifulSoup(decoded, "html.parser")
            text_parts.append(soup.get_text(" ", strip=True))
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                label = a.get_text(" ", strip=True)
                if href.startswith("http") and any(
                    k in href.lower()
                    for k in ["job", "view", "apply", "naukri", "iimjobs", "linkedin.com/jobs", "cutshort", "instahyre", "wellfound"]
                ):
                    links.append((label, href))
        elif ctype == "text/plain":
            text_parts.append(decoded)
    return "\n".join(text_parts), links


def fetch_gmail_alerts(sources_cfg: Dict[str, Any]) -> List[JobRecord]:
    """Read job alert emails safely via Gmail IMAP (zero portal ban risk)."""
    cfg = sources_cfg.get("gmail_alerts") or {}
    if not cfg.get("enabled", False):
        return []

    gmail_addr = os.getenv("GMAIL_ADDRESS", "").strip()
    app_pw = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_addr or not app_pw:
        return []

    mailbox = cfg.get("mailbox", "INBOX")
    lookback = int(cfg.get("lookback_days", 3))
    senders = [s.lower() for s in (cfg.get("sender_filters") or [])]
    since_str = (datetime.utcnow() - timedelta(days=lookback)).strftime("%d-%b-%Y")

    out: List[JobRecord] = []
    try:
        with imaplib.IMAP4_SSL("imap.gmail.com") as imap:
            imap.login(gmail_addr, app_pw)
            imap.select(mailbox, readonly=True)
            status, msg_nums = imap.search(None, f'(SINCE "{since_str}")')
            if status != "OK" or not msg_nums[0]:
                return []

            for num in msg_nums[0].split()[-40:]:
                st, data = imap.fetch(num, "(RFC822)")
                if st != "OK" or not data or not isinstance(data[0], tuple):
                    continue
                msg = email.message_from_bytes(data[0][1])
                from_hdr = _decode_str(msg.get("From", "")).lower()
                subj = _decode_str(msg.get("Subject", ""))
                if senders and not any(s in from_hdr for s in senders):
                    continue

                body_text, html_links = _extract_body_and_links(msg)
                emails = extract_emails(body_text)
                if html_links:
                    for label, href in html_links[:10]:
                        title = label if len(label) > 4 else subj
                        out.append(
                            JobRecord(
                                title=title[:120],
                                company="Via Email Alert",
                                url=href,
                                source=f"gmail_alert:{from_hdr.split('<')[-1].rstrip('>')[:30]}",
                                description=body_text[:1500],
                                hr_emails=emails,
                            )
                        )
                else:
                    for href in extract_urls(body_text)[:5]:
                        out.append(
                            JobRecord(
                                title=subj[:120],
                                company="Via Email Alert",
                                url=href,
                                source="gmail_alert",
                                description=body_text[:1500],
                                hr_emails=emails,
                            )
                        )
    except Exception:
        return []
    return out
