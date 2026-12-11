from __future__ import annotations

from typing import Any, Dict, List

import httpx
from bs4 import BeautifulSoup

from shortlistd.scrapers.base import JobRecord


def _clean(raw: str) -> str:
    return BeautifulSoup(raw or "", "html.parser").get_text(" ", strip=True)


def fetch_remotive(categories: List[str]) -> List[JobRecord]:
    out: List[JobRecord] = []
    cats = categories or ["software-dev", "product", "business"]
    for cat in cats:
        try:
            r = httpx.get(f"https://remotive.com/api/remote-jobs?category={cat}&limit=40", timeout=15.0)
            if r.status_code != 200:
                continue
            for j in r.json().get("jobs") or []:
                out.append(
                    JobRecord(
                        title=j.get("title", ""),
                        company=j.get("company_name", ""),
                        url=j.get("url", ""),
                        source="remotive",
                        location=j.get("candidate_required_location", "Remote"),
                        work_mode="remote",
                        posted_at=j.get("publication_date", ""),
                        description=_clean(j.get("description", "")),
                    )
                )
        except Exception:
            continue
    return out


def fetch_arbeitnow() -> List[JobRecord]:
    out: List[JobRecord] = []
    try:
        r = httpx.get("https://www.arbeitnow.com/api/job-board-api", timeout=15.0)
        if r.status_code != 200:
            return out
        for j in (r.json().get("data") or [])[:50]:
            out.append(
                JobRecord(
                    title=j.get("title", ""),
                    company=j.get("company_name", ""),
                    url=j.get("url", ""),
                    source="arbeitnow",
                    location=j.get("location", ""),
                    work_mode="remote" if j.get("remote") else "unknown",
                    posted_at=str(j.get("created_at", "")),
                    description=_clean(j.get("description", "")),
                )
            )
    except Exception:
        pass
    return out


def fetch_all_boards(sources_cfg: Dict[str, Any]) -> List[JobRecord]:
    rb = sources_cfg.get("remote_boards") or {}
    out: List[JobRecord] = []
    rem = rb.get("remotive") or {}
    if rem.get("enabled", True):
        out.extend(fetch_remotive(rem.get("categories") or []))
    arb = rb.get("arbeitnow") or {}
    if arb.get("enabled", True):
        out.extend(fetch_arbeitnow())
    return out
