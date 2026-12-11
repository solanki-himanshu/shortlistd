from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple


@dataclass
class ScoreBreakdown:
    score: float
    matched_track: str
    work_mode: str
    location_tier: str
    eligible_for_tailor: bool
    reasons: List[str]


def detect_work_mode(location: str, description: str) -> str:
    blob = f"{location} {description[:600]}".lower()
    if any(w in blob for w in ["remote", "work from anywhere", "wfh", "distributed"]):
        if "hybrid" in blob:
            return "hybrid"
        return "remote"
    if "hybrid" in blob:
        return "hybrid"
    if any(w in blob for w in ["on-site", "onsite", "in-office", "5 days", "work from office"]):
        return "onsite"
    return "unknown"


def match_location_tier(location: str, work_mode: str, targeting: Dict[str, Any]) -> Tuple[str, float, float]:
    loc_l = (location or "").lower()
    tiers = targeting.get("location_tiers") or []
    for tier in tiers:
        t_locs = [x.lower() for x in (tier.get("locations") or [])]
        if work_mode == "remote" and "remote" in t_locs:
            return tier.get("name", "Tier 1"), float(tier.get("bonus", 0.5)), float(tier.get("min_score", 7.0))
        if any(k in loc_l for k in t_locs):
            return tier.get("name", "Tier 1"), float(tier.get("bonus", 0.0)), float(tier.get("min_score", 7.0))
    return "Other", 0.0, float((targeting.get("scoring") or {}).get("min_tailor_score", 7.0))


def score_job(
    title: str,
    company: str,
    location: str,
    description: str,
    targeting: Dict[str, Any],
    work_mode_hint: str = "",
) -> ScoreBreakdown:
    """Universal deterministic fit scorer driven 100% by targeting.yaml."""
    title_l = (title or "").lower()
    desc_l = (description or "").lower()
    blob = f"{title_l} {desc_l}"
    reasons: List[str] = []

    # 1. Exclusion check
    seniority = targeting.get("seniority") or {}
    for ex in seniority.get("exclude") or []:
        if re.search(rf"\b{re.escape(ex.lower())}\b", title_l):
            return ScoreBreakdown(
                score=1.0,
                matched_track="Excluded",
                work_mode="unknown",
                location_tier="Other",
                eligible_for_tailor=False,
                reasons=[f"Excluded title keyword: '{ex}'"],
            )

    # 2. Best Track Match
    tracks = targeting.get("tracks") or []
    best_track_name = "General"
    best_track_score = 0.0

    for tr in tracks:
        t_titles = [t.lower() for t in (tr.get("titles") or [])]
        t_kws = [k.lower() for k in (tr.get("keywords") or [])]
        t_weight = float(tr.get("weight", 1.0))

        title_hits = sum(1 for t in t_titles if t in title_l)
        kw_hits = sum(1 for k in t_kws if k in blob)

        # Title match contributes up to 4.5 pts; keyword overlap contributes up to 3.5 pts
        raw = 0.0
        if title_hits > 0:
            raw += min(4.5, 3.3 + 0.6 * (title_hits - 1))
        else:
            # Partial word overlap with track titles
            title_words = {w for t in t_titles for w in t.split() if len(w) > 3}
            word_hits = sum(1 for w in title_words if w in title_l)
            raw += min(2.8, word_hits * 1.1)

        if t_kws:
            raw += min(3.5, (kw_hits / max(3, min(len(t_kws), 8))) * 3.5)

        weighted = raw * t_weight
        if weighted > best_track_score:
            best_track_score = weighted
            best_track_name = tr.get("name", "General")

    reasons.append(f"Track '{best_track_name}' relevance: {best_track_score:.1f}/8.0")

    # 3. Seniority bonus
    sen_bonus = 0.0
    if any(p.lower() in title_l for p in (seniority.get("preferred") or [])):
        sen_bonus = 1.0
        reasons.append("Preferred seniority match (+1.0)")
    elif any(p.lower() in title_l for p in (seniority.get("also_open_to") or [])):
        sen_bonus = 0.7
        reasons.append("Open-to seniority match (+0.7)")

    # 4. Work mode & Location tier
    work_mode = work_mode_hint if work_mode_hint and work_mode_hint != "unknown" else detect_work_mode(location, description)
    wm_cfg = (targeting.get("work_modes") or {}).get(work_mode, {})
    wm_weight = float(wm_cfg.get("weight", 0.9))
    wm_min = float(wm_cfg.get("min_score", 7.0))

    tier_name, tier_bonus, tier_min = match_location_tier(location, work_mode, targeting)
    reasons.append(f"Mode={work_mode} (x{wm_weight:.2f}), Location={tier_name} (+{tier_bonus:.1f})")

    total = min(10.0, max(0.0, (best_track_score + sen_bonus + tier_bonus) * wm_weight))
    total = round(total, 2)

    global_min = float((targeting.get("scoring") or {}).get("min_tailor_score", 7.0))
    required_threshold = max(global_min, wm_min, tier_min) if tier_name != "Other" else max(global_min, wm_min)
    eligible = total >= required_threshold

    return ScoreBreakdown(
        score=total,
        matched_track=best_track_name,
        work_mode=work_mode,
        location_tier=tier_name,
        eligible_for_tailor=eligible,
        reasons=reasons,
    )
