from __future__ import annotations

from typing import Any, Dict, List

import httpx
from bs4 import BeautifulSoup

from shortlistd.scrapers.base import JobRecord


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    return BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)


def fetch_greenhouse(slugs: List[str]) -> List[JobRecord]:
    out: List[JobRecord] = []
    for slug in slugs:
        try:
            r = httpx.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", timeout=15.0)
            if r.status_code != 200:
                continue
            for j in r.json().get("jobs") or []:
                out.append(
                    JobRecord(
                        title=j.get("title", ""),
                        company=slug.capitalize(),
                        url=j.get("absolute_url", ""),
                        source=f"greenhouse:{slug}",
                        location=(j.get("location") or {}).get("name", ""),
                        posted_at=j.get("updated_at", ""),
                        description=_strip_html(j.get("content", "")),
                    )
                )
        except Exception:
            continue
    return out


def fetch_lever(slugs: List[str]) -> List[JobRecord]:
    out: List[JobRecord] = []
    for slug in slugs:
        try:
            r = httpx.get(f"https://api.lever.co/v0/postings/{slug}?mode=json", timeout=15.0)
            if r.status_code != 200:
                continue
            for j in r.json() or []:
                cats = j.get("categories") or {}
                out.append(
                    JobRecord(
                        title=j.get("text", ""),
                        company=slug.capitalize(),
                        url=j.get("hostedUrl", ""),
                        source=f"lever:{slug}",
                        location=cats.get("location", ""),
                        work_mode=j.get("workplaceType", "unknown").lower(),
                        description=j.get("descriptionPlain", "") or _strip_html(j.get("description", "")),
                    )
                )
        except Exception:
            continue
    return out


def fetch_ashby(slugs: List[str]) -> List[JobRecord]:
    out: List[JobRecord] = []
    for slug in slugs:
        try:
            r = httpx.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=15.0)
            if r.status_code != 200:
                continue
            for j in r.json().get("jobs") or []:
                loc = j.get("location", "")
                is_rem = bool(j.get("isRemote", False))
                out.append(
                    JobRecord(
                        title=j.get("title", ""),
                        company=slug.capitalize(),
                        url=j.get("jobUrl", "") or j.get("applyUrl", ""),
                        source=f"ashby:{slug}",
                        location=loc,
                        work_mode="remote" if is_rem else "unknown",
                        posted_at=j.get("publishedAt", ""),
                        description=_strip_html(j.get("descriptionHtml", "") or j.get("descriptionPlain", "")),
                    )
                )
        except Exception:
            continue
    return out


def fetch_all_ats(sources_cfg: Dict[str, Any]) -> List[JobRecord]:
    ats = sources_cfg.get("ats_boards") or {}
    records: List[JobRecord] = []
    records.extend(fetch_greenhouse(ats.get("greenhouse") or []))
    records.extend(fetch_lever(ats.get("lever") or []))
    records.extend(fetch_ashby(ats.get("ashby") or []))
    return records
