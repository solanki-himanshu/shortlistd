from __future__ import annotations

import os
import time
from typing import Any, Dict, List

import httpx

from shortlistd.scrapers.base import JobRecord, extract_emails


def _run_actor(actor_slug: str, payload: Dict[str, Any], token: str) -> List[Dict[str, Any]]:
    actor = actor_slug.replace("/", "~")
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        start = httpx.post(
            f"https://api.apify.com/v2/acts/{actor}/runs",
            headers=headers,
            json=payload,
            timeout=20.0,
        )
        if start.status_code not in (200, 201):
            return []
        rd = start.json().get("data") or {}
        run_id, dataset_id = rd.get("id"), rd.get("defaultDatasetId")
        if not run_id or not dataset_id:
            return []

        for _ in range(25):
            time.sleep(3)
            poll = httpx.get(f"https://api.apify.com/v2/actor-runs/{run_id}", headers=headers, timeout=10.0)
            st = (poll.json().get("data") or {}).get("status", "")
            if st == "SUCCEEDED":
                break
            if st in ("FAILED", "ABORTED", "TIMED-OUT"):
                return []

        items_resp = httpx.get(
            f"https://api.apify.com/v2/datasets/{dataset_id}/items?format=json&clean=true",
            headers=headers,
            timeout=20.0,
        )
        return items_resp.json() or [] if items_resp.status_code == 200 else []
    except Exception:
        return []


def fetch_apify_jobs(sources_cfg: Dict[str, Any]) -> List[JobRecord]:
    """Optional multi-actor Apify adapter (LinkedIn, Naukri, IIMJobs, etc.) with monthly USD cap."""
    cfg = sources_cfg.get("apify") or {}
    if not cfg.get("enabled", False):
        return []

    token = os.getenv("APIFY_TOKEN", "").strip()
    if not token:
        return []

    limit_usd = float(os.getenv("APIFY_MONTHLY_LIMIT_USD", cfg.get("monthly_limit_usd", 4.50)))
    headers = {"Authorization": f"Bearer {token}"}
    try:
        u_resp = httpx.get("https://api.apify.com/v2/users/me/usage/monthly", headers=headers, timeout=10.0)
        if u_resp.status_code == 200:
            total_usd = float((u_resp.json().get("data") or {}).get("totalUsageCreditsUsdAfterVolumeDiscount", 0.0))
            if total_usd >= limit_usd:
                return []
    except Exception:
        pass

    # Support either structured `runs: [{actor, input}, ...]` or legacy `actor` + `search_urls`
    runs_cfg: List[Dict[str, Any]] = list(cfg.get("runs") or [])
    urls = cfg.get("search_urls") or []
    if not runs_cfg and urls:
        runs_cfg = [{"actor": cfg.get("actor", "curious_coder/linkedin-jobs-scraper"), "input": {"urls": urls, "count": int(cfg.get("count", 25))}}]

    out: List[JobRecord] = []
    for entry in runs_cfg:
        actor = entry.get("actor", "")
        payload = entry.get("input") or {}
        if not actor or not payload:
            continue
        for it in _run_actor(actor, payload, token):
            desc = it.get("descriptionText") or it.get("jobDescription") or it.get("description") or ""
            loc = it.get("location") or it.get("locations") or ""
            if isinstance(loc, list):
                loc = ", ".join(x.get("name", str(x)) if isinstance(x, dict) else str(x) for x in loc)
            elif isinstance(loc, dict):
                loc = loc.get("name", "")
            comp = it.get("companyName") or it.get("company") or it.get("company_name") or ""
            if isinstance(comp, dict):
                comp = comp.get("name", "")
            out.append(
                JobRecord(
                    title=str(it.get("title") or it.get("jobTitle") or it.get("designation") or ""),
                    company=str(comp),
                    url=str(it.get("link") or it.get("jobUrl") or it.get("jdURL") or it.get("url") or ""),
                    source=f"apify:{actor}",
                    location=str(loc),
                    posted_at=str(it.get("postedAt") or it.get("createdDate") or ""),
                    description=str(desc),
                    hr_emails=extract_emails(str(desc)),
                )
            )
    return out
