from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from shortlistd.llm import LLMRouter

INTENT_TAGS = {
    "difficult": {"pnl", "analytics", "ops", "0-to-1", "consulting", "negotiation"},
    "challenging": {"pnl", "analytics", "ops", "0-to-1", "consulting", "negotiation"},
    "complex": {"pnl", "analytics", "ops", "0-to-1", "consulting"},
    "project": {"product", "ops", "0-to-1", "consulting", "automation"},
    "product": {"product", "prd", "figma", "ux", "0-to-1", "growth"},
    "failure": {"ops", "analytics", "pnl"},
    "mistake": {"ops", "analytics", "pnl"},
    "conflict": {"negotiation", "leadership", "b2b", "founders-office"},
    "leadership": {"leadership", "ops", "strategy", "founder"},
    "team": {"leadership", "ops", "product"},
    "data": {"analytics", "sql", "tableau", "pricing", "pnl"},
    "analytics": {"analytics", "sql", "tableau", "pricing"},
    "growth": {"growth", "gtm", "d2c", "category", "conversion"},
    "achievement": {"pnl", "growth", "0-to-1", "negotiation"},
    "proud": {"pnl", "0-to-1", "growth", "negotiation"},
}


def _bullet_fallback_answer(q: str, master_resume: Dict[str, Any], cand_ctx: Dict[str, Any]) -> str:
    """Rank resume bullets by question relevance so deterministic mode gives project-grounded answers."""
    q_words = set(re.findall(r"[a-z0-9]{3,}", q.lower()))
    target_tags: set[str] = set()
    for w in q_words:
        target_tags.update(INTENT_TAGS.get(w, set()))

    scored: List[Tuple[float, str, str, str]] = []
    for exp in master_resume.get("experience") or []:
        comp = exp.get("company", "")
        role = exp.get("role", "")
        for b in exp.get("bullets") or []:
            txt = b.get("text", "")
            b_tags = {t.lower() for t in (b.get("tags") or [])}
            b_words = set(re.findall(r"[a-z0-9]{3,}", txt.lower()))
            overlap = len(q_words & b_words) * 2.0 + len(target_tags & b_tags) * 2.5
            score = overlap + float(b.get("weight", 5)) * 0.25
            scored.append((score, role, comp, txt))

    scored.sort(key=lambda x: -x[0])
    top = scored[:2]
    if not top:
        return f"Availability: {cand_ctx.get('availability', 'Immediate')}."

    parts = [f"As {role} at {comp}: {txt}" for _, role, comp, txt in top]
    return " ".join(parts)


def answer_questions(
    questions: List[str],
    qa_bank: Dict[str, Any],
    master_resume: Dict[str, Any],
    job_context: str = "",
    llm: LLMRouter | None = None,
) -> List[Dict[str, str]]:
    """Answer screening questions via qa_bank.yaml pattern match + optional LLM + resume-ranked fallback."""
    bank_entries = qa_bank.get("questions") or []
    cand_ctx = qa_bank.get("candidate_context") or {}
    router = llm or LLMRouter()

    results: List[Dict[str, str]] = []
    for raw_q in questions:
        q = raw_q.strip()
        if not q:
            continue
        q_l = q.lower()
        matched_answer = ""
        matched_id = ""

        # 1. Deterministic qa_bank pattern match
        best_hits = 0
        for entry in bank_entries:
            patterns = [p.lower() for p in (entry.get("patterns") or [])]
            hits = sum(1 for p in patterns if p in q_l)
            if hits > best_hits:
                best_hits = hits
                matched_answer = (entry.get("answer") or "").strip()
                matched_id = entry.get("id", "qa_bank")

        if matched_answer:
            results.append({"question": q, "answer": matched_answer, "source": f"qa_bank:{matched_id}"})
            continue

        # 2. Optional LLM synthesis grounded strictly in master_resume + candidate_context
        header = master_resume.get("header") or {}
        summary_lines = [
            f"Candidate: {header.get('name', '')} | Experience: {header.get('experience_years', '')}",
            f"Availability: {cand_ctx.get('availability', '')}",
            f"Work auth: {cand_ctx.get('work_authorization', '')}",
        ]
        for exp in (master_resume.get("experience") or [])[:4]:
            summary_lines.append(f"- {exp.get('role')} at {exp.get('company')} ({exp.get('dates')})")
            for b in exp.get("bullets") or []:
                summary_lines.append(f"  * {b.get('text', '')}")

        prompt = (
            f"Answer this job application screening question concisely (2-4 sentences, first person, no fabricated metrics).\n"
            f"Question: {q}\n"
            f"Job Context: {job_context[:800]}\n\n"
            f"Candidate Facts:\n" + "\n".join(summary_lines)
        )
        llm_res = router.complete(prompt, system="You are a concise, factual career assistant.")
        if llm_res.text:
            results.append({"question": q, "answer": llm_res.text, "source": f"llm:{llm_res.provider}"})
        else:
            # 3. Resume-ranked deterministic fallback (grounded in matching project bullets)
            ans = _bullet_fallback_answer(q, master_resume, cand_ctx)
            results.append({"question": q, "answer": ans, "source": "resume_match"})

    return results
