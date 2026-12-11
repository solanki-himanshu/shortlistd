from __future__ import annotations

from typing import Any, Dict, List

from shortlistd.llm import LLMRouter


def answer_questions(
    questions: List[str],
    qa_bank: Dict[str, Any],
    master_resume: Dict[str, Any],
    job_context: str = "",
    llm: LLMRouter | None = None,
) -> List[Dict[str, str]]:
    """Answer screening questions via qa_bank.yaml exact/pattern match + optional LLM."""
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
        for exp in (master_resume.get("experience") or [])[:3]:
            summary_lines.append(f"- {exp.get('role')} at {exp.get('company')} ({exp.get('dates')})")
            for b in (exp.get("bullets") or [])[:3]:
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
            # 3. Clean deterministic fallback
            fallback = (
                f"With {header.get('experience_years', 'relevant')} experience across "
                + ", ".join(f"{e.get('role')} at {e.get('company')}" for e in (master_resume.get("experience") or [])[:2])
                + f", I bring hands-on execution aligned with this role. Availability: {cand_ctx.get('availability', 'Immediate')}."
            )
            results.append({"question": q, "answer": fallback, "source": "deterministic"})

    return results
