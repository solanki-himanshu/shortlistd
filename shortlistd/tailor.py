from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.shared import Inches, Pt, RGBColor
from pypdf import PdfReader

from shortlistd.llm import LLMRouter


def find_chrome_binary() -> Optional[str]:
    env_bin = os.getenv("CHROME_BINARY", "").strip()
    if env_bin and Path(env_bin).exists():
        return env_bin
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def _safe_slug(text: str, max_len: int = 32) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (text or "").strip()).strip("_")
    return cleaned[:max_len] or "item"


def select_bullets_for_jd(
    master_resume: Dict[str, Any],
    targeting: Dict[str, Any],
    job_title: str,
    job_description: str,
    matched_track: str,
    max_total_bullets: int = 12,
) -> List[Dict[str, Any]]:
    """Select and order highest-signal bullets from master_resume.yaml for a 1-page tailored resume."""
    jd_words = set(re.findall(r"[a-z0-9\+#\-]{3,}", f"{job_title} {job_description}".lower()))
    track_tags: set[str] = set()
    for tr in targeting.get("tracks") or []:
        if tr.get("name") == matched_track:
            track_tags = {t.lower() for t in (tr.get("resume_tags") or [])}
            break

    experiences = master_resume.get("experience") or []
    scored_exp: List[Dict[str, Any]] = []

    # First pass: score every bullet against JD + track tags
    all_scored: List[Tuple[int, int, float, str]] = []
    for e_idx, exp in enumerate(experiences):
        bullets = exp.get("bullets") or []
        scored_b = []
        for b_idx, b in enumerate(bullets):
            txt = b.get("text", "")
            b_tags = {t.lower() for t in (b.get("tags") or [])}
            base_w = float(b.get("weight", 5))
            tag_overlap = len(b_tags & track_tags) * 2.2
            b_words = set(re.findall(r"[a-z0-9\+#\-]{3,}", txt.lower()))
            jd_overlap = min(6.0, len(b_words & jd_words) * 0.45)
            total_s = base_w + tag_overlap + jd_overlap
            scored_b.append((b_idx, total_s, txt))
            all_scored.append((e_idx, b_idx, total_s, txt))
        scored_exp.append({"meta": exp, "bullets": scored_b})

    # Keep at least top 1-2 bullets per role while capping total bullets to fit cleanly on 1 page
    keep_keys: set[Tuple[int, int]] = set()
    for e_idx, entry in enumerate(scored_exp):
        top_for_role = sorted(entry["bullets"], key=lambda x: -x[1])
        min_keep = 2 if e_idx < 2 else 1
        for b_idx, _, _ in top_for_role[:min_keep]:
            keep_keys.add((e_idx, b_idx))

    remaining = sorted(
        [x for x in all_scored if (x[0], x[1]) not in keep_keys],
        key=lambda x: -x[2],
    )
    for e_idx, b_idx, _, _ in remaining:
        if len(keep_keys) >= max_total_bullets:
            break
        keep_keys.add((e_idx, b_idx))

    tailored_roles: List[Dict[str, Any]] = []
    for e_idx, entry in enumerate(scored_exp):
        chosen = [txt for b_idx, _, txt in entry["bullets"] if (e_idx, b_idx) in keep_keys]
        if chosen:
            role_copy = dict(entry["meta"])
            role_copy["selected_bullets"] = chosen
            tailored_roles.append(role_copy)
    return tailored_roles


def _optional_llm_polish(
    roles: List[Dict[str, Any]],
    job_title: str,
    job_description: str,
    llm: LLMRouter,
) -> List[Dict[str, Any]]:
    """Optionally align bullet phrasing to JD keywords when an LLM is available; preserves all numbers."""
    if llm.active_provider() == "deterministic" or not job_description.strip():
        return roles
    # Only polish if explicitly enabled via env (defaults off to keep batch runs fast & deterministic)
    if os.getenv("SHORTLISTD_LLM_POLISH_BULLETS", "0") != "1":
        return roles

    for role in roles[:2]:
        bullets = role.get("selected_bullets") or []
        prompt = (
            f"Lightly align these resume bullets to the target role '{job_title}' without inventing or altering any numbers/metrics.\n"
            f"Keep each bullet concise (1-2 lines). Return ONLY the bullets one per line starting with '- '.\n\n"
            f"JD snippet:\n{job_description[:1200]}\n\n"
            f"Bullets:\n" + "\n".join(f"- {b}" for b in bullets)
        )
        res = llm.complete(prompt, system="Strict factual resume editor. Never fabricate metrics.")
        if res.text:
            parsed = [ln.lstrip("-• ").strip() for ln in res.text.splitlines() if ln.strip().startswith(("-", "•"))]
            if len(parsed) == len(bullets):
                role["selected_bullets"] = parsed
    return roles


def _write_docx(resume_data: Dict[str, Any], roles: List[Dict[str, Any]], dest: Path) -> None:
    header = resume_data.get("header") or {}
    education = resume_data.get("education") or []
    leadership = resume_data.get("leadership") or []
    skills = resume_data.get("skills") or []

    doc = Document()
    for sec in doc.sections:
        sec.page_width = Inches(8.27)
        sec.page_height = Inches(11.69)
        sec.top_margin = Inches(0.38)
        sec.bottom_margin = Inches(0.36)
        sec.left_margin = Inches(0.45)
        sec.right_margin = Inches(0.45)

    def set_sp(p, before=0, after=0, line=1.08):
        pf = p.paragraph_format
        pf.space_before = Pt(before)
        pf.space_after = Pt(after)
        pf.line_spacing = line

    def add_r(p, text, size=9.0, bold=False, italic=False, underline=False, color=(17, 24, 39)):
        r = p.add_run(text)
        r.font.name = "Calibri"
        r.font.size = Pt(size)
        r.bold = bold
        r.italic = italic
        r.underline = underline
        r.font.color.rgb = RGBColor(*color)
        return r

    def heading(title: str, right: str = "") -> None:
        p = doc.add_paragraph()
        set_sp(p, 5.5, 2.0, 1.05)
        if right:
            p.paragraph_format.tab_stops.add_tab_stop(Inches(3.68), WD_TAB_ALIGNMENT.CENTER)
            p.paragraph_format.tab_stops.add_tab_stop(Inches(7.37), WD_TAB_ALIGNMENT.RIGHT)
            add_r(p, "\t", size=10.0)
            add_r(p, title, size=10.2, bold=True, underline=True)
            add_r(p, f"\t{right}", size=9.2, bold=True)
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_r(p, title, size=10.2, bold=True, underline=True)

    p_name = doc.add_paragraph()
    p_name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_sp(p_name, 0, 1.5, 1.05)
    add_r(p_name, header.get("name", ""), size=14.5, bold=True)

    contact_parts = [p for p in [header.get("location"), header.get("email"), header.get("phone"), header.get("linkedin")] if p]
    p_c = doc.add_paragraph()
    p_c.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_sp(p_c, 0, 3, 1.05)
    add_r(p_c, "  •  ".join(contact_parts), size=8.8, color=(55, 65, 81))

    if education:
        heading("Education")
        for ed in education:
            p1 = doc.add_paragraph()
            p1.paragraph_format.tab_stops.add_tab_stop(Inches(7.37), WD_TAB_ALIGNMENT.RIGHT)
            set_sp(p1, 1.5, 0.2, 1.05)
            add_r(p1, ed.get("degree", ""), size=9.1, bold=True)
            add_r(p1, f"\t{ed.get('years', '')}", size=8.9)

            p2 = doc.add_paragraph()
            p2.paragraph_format.tab_stops.add_tab_stop(Inches(7.37), WD_TAB_ALIGNMENT.RIGHT)
            set_sp(p2, 0, 1.5, 1.05)
            add_r(p2, ed.get("institution", ""), size=8.9)
            add_r(p2, f"\t{ed.get('location', '')}", size=8.9)

    heading("Professional Experience", right=header.get("experience_years", ""))
    for role in roles:
        p1 = doc.add_paragraph()
        p1.paragraph_format.tab_stops.add_tab_stop(Inches(7.37), WD_TAB_ALIGNMENT.RIGHT)
        set_sp(p1, 3.0, 0.2, 1.05)
        add_r(p1, role.get("company", ""), size=9.2, bold=True)
        add_r(p1, f"\t{role.get('location', '')}", size=8.9)

        p2 = doc.add_paragraph()
        p2.paragraph_format.tab_stops.add_tab_stop(Inches(7.37), WD_TAB_ALIGNMENT.RIGHT)
        set_sp(p2, 0, 1.5, 1.05)
        add_r(p2, role.get("role", ""), size=9.0, bold=True)
        if role.get("role_sub"):
            add_r(p2, f" {role['role_sub']}", size=8.9, italic=True)
        add_r(p2, f"\t{role.get('dates', '')}", size=8.9)

        for b_txt in role.get("selected_bullets") or []:
            pb = doc.add_paragraph()
            pb.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            pb.paragraph_format.left_indent = Inches(0.16)
            pb.paragraph_format.first_line_indent = Inches(-0.12)
            set_sp(pb, 0.5, 1.2, 1.06)
            add_r(pb, "•  ", size=8.7, bold=True)
            add_r(pb, b_txt, size=8.8)

    if leadership:
        heading("Leadership & Activities")
        for item in leadership[:3]:
            pb = doc.add_paragraph()
            pb.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            pb.paragraph_format.left_indent = Inches(0.16)
            pb.paragraph_format.first_line_indent = Inches(-0.12)
            set_sp(pb, 0.5, 1.2, 1.06)
            add_r(pb, "•  ", size=8.7, bold=True)
            add_r(pb, item.get("text", ""), size=8.8)

    if skills:
        heading("Skills & Interests")
        for sk in skills:
            ps = doc.add_paragraph()
            set_sp(ps, 0.5, 1.2, 1.06)
            add_r(ps, sk.get("label", ""), size=8.8, bold=True)
            add_r(ps, sk.get("value", ""), size=8.8)

    dest.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dest))


def _render_pdf(resume_data: Dict[str, Any], roles: List[Dict[str, Any]], pdf_path: Path, chrome_bin: str) -> int:
    header = resume_data.get("header") or {}
    education = resume_data.get("education") or []
    leadership = resume_data.get("leadership") or []
    skills = resume_data.get("skills") or []

    edu_html = "\n".join(
        f"""<div class="edu-item">
          <div class="row"><strong>{html.escape(e.get('degree',''))}</strong><span>{html.escape(e.get('years',''))}</span></div>
          <div class="row"><span>{html.escape(e.get('institution',''))}</span><span>{html.escape(e.get('location',''))}</span></div>
        </div>"""
        for e in education
    )

    exp_html = "\n".join(
        f"""<div class="job">
          <div class="row"><strong>{html.escape(r.get('company',''))}</strong><span>{html.escape(r.get('location',''))}</span></div>
          <div class="row job-role"><span><strong>{html.escape(r.get('role',''))}</strong> <span class="role-sub">{html.escape(r.get('role_sub',''))}</span></span><span>{html.escape(r.get('dates',''))}</span></div>
          <ul>{"".join(f"<li>{html.escape(b)}</li>" for b in (r.get('selected_bullets') or []))}</ul>
        </div>"""
        for r in roles
    )

    lead_html = "\n".join(f"<li>{html.escape(x.get('text',''))}</li>" for x in leadership[:3])
    skills_html = "\n".join(
        f'<div class="skill-row"><strong>{html.escape(s.get("label",""))}</strong>{html.escape(s.get("value",""))}</div>'
        for s in skills
    )

    contact_parts = [html.escape(p) for p in [header.get("location"), header.get("email"), header.get("phone"), header.get("linkedin")] if p]
    exp_yrs = html.escape(header.get("experience_years", ""))

    doc_html = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
  @page {{ size: A4; margin: 9.5mm 11.4mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "PT Sans", "Gill Sans", Calibri, Arial, sans-serif;
    color: #111827;
    font-size: 8.8pt;
    line-height: 1.24;
    margin: 0;
  }}
  .hdr {{ text-align: center; margin-bottom: 4px; }}
  .hdr h1 {{ font-size: 14.8pt; margin: 0 0 1px 0; font-weight: 700; }}
  .hdr .sub {{ font-size: 8.6pt; color: #374151; }}
  .sec-wrap {{ position: relative; text-align: center; margin: 6px 0 3px 0; }}
  .sec-title {{ font-size: 9.8pt; font-weight: 700; text-decoration: underline; text-underline-offset: 2px; }}
  .sec-right {{ position: absolute; right: 0; top: 0; font-size: 9.0pt; font-weight: 700; }}
  .row {{ display: flex; justify-content: space-between; align-items: baseline; gap: 10px; }}
  .edu-item {{ margin-bottom: 2.5px; }}
  .job {{ margin-bottom: 5px; }}
  .job-role {{ margin-bottom: 2px; }}
  .role-sub {{ font-style: italic; }}
  ul {{ margin: 1px 0 2px 0; padding-left: 14px; }}
  li {{ text-align: justify; margin-bottom: 2px; }}
  .skill-row {{ margin-bottom: 1.8px; }}
</style>
</head>
<body>
  <div class="hdr">
    <h1>{html.escape(header.get('name', ''))}</h1>
    <div class="sub">{" &nbsp;•&nbsp; ".join(contact_parts)}</div>
  </div>
  {f'<div class="sec-wrap"><span class="sec-title">Education</span></div>{edu_html}' if education else ''}
  <div class="sec-wrap"><span class="sec-title">Professional Experience</span><span class="sec-right">{exp_yrs}</span></div>
  {exp_html}
  {f'<div class="sec-wrap"><span class="sec-title">Leadership &amp; Activities</span></div><ul>{lead_html}</ul>' if leadership else ''}
  {f'<div class="sec-wrap"><span class="sec-title">Skills &amp; Interests</span></div>{skills_html}' if skills else ''}
</body>
</html>"""

    tmp_html = pdf_path.with_suffix(".tmp.html")
    tmp_html.write_text(doc_html, encoding="utf-8")
    try:
        subprocess.run(
            [
                chrome_bin,
                "--headless",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={pdf_path}",
                f"file://{tmp_html}",
            ],
            check=True,
            capture_output=True,
        )
    finally:
        if tmp_html.exists():
            tmp_html.unlink()

    return len(PdfReader(str(pdf_path)).pages)


def generate_tailored_resume(
    master_resume: Dict[str, Any],
    targeting: Dict[str, Any],
    job: Dict[str, Any],
    out_dir: Path,
    llm: Optional[LLMRouter] = None,
) -> Tuple[str, str]:
    """Generate a strictly 1-page tailored DOCX + PDF for a specific job. Returns (pdf_path, docx_path)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    name_slug = _safe_slug((master_resume.get("header") or {}).get("name", "Resume"), 24)
    raw_comp = (job.get("company") or "").strip()
    if raw_comp.lower() in ("", "unknown company", "direct / group share", "via email alert"):
        comp_slug = ""
    else:
        comp_slug = _safe_slug(raw_comp, 28)
    role_slug = _safe_slug(job.get("title", "Role"), 42)
    parts = [p for p in (name_slug, comp_slug, role_slug) if p]
    base_name = "_".join(parts)

    docx_path = out_dir / f"{base_name}.docx"
    pdf_path = out_dir / f"{base_name}.pdf"

    router = llm or LLMRouter()
    chrome_bin = find_chrome_binary()

    # Iteratively trim max_total_bullets if PDF exceeds 1 page
    for cap in (12, 10, 9, 8):
        roles = select_bullets_for_jd(
            master_resume=master_resume,
            targeting=targeting,
            job_title=job.get("title", ""),
            job_description=job.get("description", ""),
            matched_track=job.get("matched_track", ""),
            max_total_bullets=cap,
        )
        roles = _optional_llm_polish(roles, job.get("title", ""), job.get("description", ""), router)
        _write_docx(master_resume, roles, docx_path)
        if not chrome_bin:
            return ("", str(docx_path))
        pages = _render_pdf(master_resume, roles, pdf_path, chrome_bin)
        if pages <= 1:
            break

    return (str(pdf_path), str(docx_path))
