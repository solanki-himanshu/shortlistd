from __future__ import annotations

import os
import time
from typing import Any, Dict, List

import httpx

from shortlistd.scrapers.base import JobRecord


def fetch_apify_jobs(sources_cfg: Dict[str, Any]) -> List[JobRecord]:
    """Optional Apify adapter (e.g. curious_coder/linkedin-jobs-scraper) with monthly USD cap."""
    cfg = sources_cfg.get("apify") or {}
    if not cfg.get("enabled", False):
        return []

    token = os.getenv("APIFY_TOKEN", "").strip()
    urls = cfg.get("search_urls") or []
    if not token or not urls:
        return []

    actor = cfg.get("actor", "curious_coder/linkedin-jobs-scraper").replace("/", "~")
    limit_usd = float(os.getenv("APIFY_MONTHLY_LIMIT_USD", cfg.get("monthly_limit_usd", 4.50)))
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    # Check current month usage before spending credits
    try:
        u_resp = httpx.get("https://api.apify.com/v2/users/me/usage/monthly", headers=headers, timeout=10.0)
        if u_resp.status_code == 200:
            total_usd = float((u_resp.json().get("data") or {}).get("totalUsageCreditsUsdAfterVolumeDiscount", 0.0))
            if total_usd >= limit_usd:
                return []
    except Exception:
        pass

    out: List[JobRecord] = []
    try:
        start = httpx.post(
            f"https://api.apify.com/v2/acts/{actor}/runs",
            headers=headers,
            json={"urls": urls, "count": 50},
            timeout=20.0,
        )
        if start.status_code not in (200, 201):
            return []
        run_data = start.json().get("data") or {}
        run_id = run_data.get("id")
        dataset_id = run_data.get("defaultDatasetId")
        if not run_id or not dataset_id:
            return []

        for _ in range(18):
            time.sleep(5)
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
        if items_resp.status_code == 200:
            for it in items_resp.json() or []:
                out.append(
                    JobRecord(
                        title=it.get("title") or it.get("jobTitle") or "",
                        company=it.get("companyName") or it.get("company") or "",
                        url=it.get("link") or it.get("jobUrl") or it.get("url") or "",
                        source=f"apify:{actor}",
                        location=it.get("location") or "",
                        posted_at=it.get("postedAt") or "",
                        description=it.get("descriptionText") or it.get("description") or "",
                    )
                )
    except Exception:
        return []
    return out
