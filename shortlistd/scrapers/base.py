from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")


def extract_emails(text: str) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for e in EMAIL_RE.findall(text or ""):
        el = e.lower()
        if el.endswith((".png", ".jpg", ".jpeg", ".gif")):
            continue
        if el not in seen:
            seen.add(el)
            out.append(e)
    return out


def extract_urls(text: str) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for u in URL_RE.findall(text or ""):
        u_clean = u.rstrip(".,;:)")
        if u_clean not in seen:
            seen.add(u_clean)
            out.append(u_clean)
    return out


@dataclass
class JobRecord:
    title: str
    company: str
    url: str
    source: str
    location: str = ""
    work_mode: str = "unknown"
    posted_at: str = ""
    description: str = ""
    hr_emails: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        emails = self.hr_emails or extract_emails(self.description)
        return {
            "title": self.title,
            "company": self.company,
            "url": self.url,
            "source": self.source,
            "location": self.location,
            "work_mode": self.work_mode,
            "posted_at": self.posted_at,
            "description": self.description,
            "hr_emails": emails,
        }
