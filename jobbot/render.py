"""ATS-safe DOCX/PDF rendering.

Layout choices that keep ATS parsers happy:
- one column; no tables, text boxes, images or icons
- contact details in the body (many parsers skip Word headers and footers)
- standard section names: Summary, Skills, Professional Experience, Education, Certifications
- real Word bullets, a common font, consistent MM/YYYY dates
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from .tailor import TailoredResume

FONT = "Calibri"
ACCENT = RGBColor(0x1F, 0x3A, 0x5F)


def _base_doc() -> Document:
    doc = Document()
    for s in doc.sections:
        s.top_margin = s.bottom_margin = Inches(0.6)
        s.left_margin = s.right_margin = Inches(0.7)
    st = doc.styles["Normal"]
    st.font.name = FONT
    st.font.size = Pt(10.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    pf = st.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(2)
    pf.line_spacing = 1.05
    return doc


def _heading(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(3)
    r = p.add_run(text.upper())
    r.bold = True
    r.font.size = Pt(11)
    r.font.color.rgb = ACCENT
    # bottom border on the paragraph (a border, not a drawn shape)
    pPr = p._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "1F3A5F")):
        bottom.set(qn(k), v)
    bdr.append(bottom)
    pPr.append(bdr)


def _bullet(doc: Document, text: str) -> None:
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.left_indent = Inches(0.22)
    p.add_run(text)


def _right_tab(p, text_left: str, text_right: str, bold_left=True, italic_right=False) -> None:
    sec = p.part.document.sections[0]
    width = sec.page_width - sec.left_margin - sec.right_margin
    p.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
    r = p.add_run(text_left)
    r.bold = bold_left
    r2 = p.add_run("\t" + text_right)
    r2.italic = italic_right


def render_resume(t: TailoredResume, master: dict, path: Path) -> Path:
    c = master.get("contact", {})
    doc = _base_doc()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(c.get("name", ""))
    r.bold = True
    r.font.size = Pt(18)
    r.font.color.rgb = ACCENT

    p = doc.add_paragraph(" | ".join(x for x in (
        c.get("location"), c.get("phone"), c.get("email"), c.get("linkedin")) if x))
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(t.headline)
    r.bold = True
    r.font.size = Pt(11)

    _heading(doc, "Professional Summary")
    doc.add_paragraph(t.summary)

    _heading(doc, "Skills")
    for g in t.skills:
        p = doc.add_paragraph()
        p.add_run(f"{g.category}: ").bold = True
        p.add_run(", ".join(g.items))

    _heading(doc, "Professional Experience")
    roles = {r["id"]: r for r in master.get("experience") or []}
    prev_company = None
    for tr in t.experience:
        role = roles.get(tr.role_id)
        if not role:
            continue
        company = role["company"] + (f" (via {role['via']})" if role.get("via") else "")
        if company != prev_company:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(6)
            _right_tab(p, company, role.get("location", "Remote") if role.get("location") else "")
        prev_company = company
        p = doc.add_paragraph()
        title = role["title"] + (f" ({role['type']})" if role.get("type") else "")
        _right_tab(p, title, f"{role.get('start','')} – {role.get('end','')}", bold_left=False, italic_right=False)
        p.runs[0].italic = True
        if role.get("note"):
            n = doc.add_paragraph()
            r = n.add_run(role["note"])
            r.italic = True
            r.font.size = Pt(9.5)
        for b in tr.bullets:
            _bullet(doc, b.text)

    _heading(doc, "Education")
    for e in master.get("education") or []:
        p = doc.add_paragraph()
        _right_tab(p, f"{e['degree']}, {e['school']}, {e.get('location','')}", e.get("date", ""), bold_left=False)

    if master.get("certifications"):
        _heading(doc, "Certifications")
        from .tailor import _s
        for cert in master["certifications"]:
            _bullet(doc, _s(cert))

    if master.get("languages"):
        _heading(doc, "Languages")
        doc.add_paragraph(", ".join(master["languages"]))

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.core_properties.author = c.get("name", "")
    doc.core_properties.title = f"{c.get('name','')} Resume"
    doc.save(path)
    return path


def render_cover_letter(body: str, master: dict, company: str, title: str, path: Path) -> Path:
    c = master.get("contact", {})
    doc = _base_doc()
    doc.styles["Normal"].font.size = Pt(11)
    p = doc.add_paragraph()
    r = p.add_run(c.get("name", ""))
    r.bold = True
    r.font.size = Pt(14)
    doc.add_paragraph(" | ".join(x for x in (c.get("location"), c.get("phone"), c.get("email"), c.get("linkedin")) if x))
    doc.add_paragraph()
    doc.add_paragraph(f"Re: {title}, {company}")
    doc.add_paragraph()
    doc.add_paragraph("Dear Hiring Team,")
    for para in [x.strip() for x in body.split("\n") if x.strip()]:
        doc.add_paragraph(para).paragraph_format.space_after = Pt(8)
    doc.add_paragraph("Sincerely,")
    doc.add_paragraph(c.get("name", ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path


def _soffice() -> Optional[str]:
    for cand in ("soffice", "libreoffice"):
        if shutil.which(cand):
            return shutil.which(cand)
    mac = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    if os.path.exists(mac):
        return mac
    win = r"C:\Program Files\LibreOffice\program\soffice.exe"
    if os.path.exists(win):
        return win
    return None


def to_pdf(docx_path: Path) -> Optional[Path]:
    """DOCX -> PDF via LibreOffice, or MS Word through docx2pdf if installed."""
    out = docx_path.with_suffix(".pdf")
    exe = _soffice()
    if exe:
        try:
            subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", str(docx_path.parent), str(docx_path)],
                           check=True, capture_output=True, timeout=120)
            return out if out.exists() else None
        except (subprocess.SubprocessError, OSError):
            pass
    if platform.system() in ("Darwin", "Windows"):
        try:
            from docx2pdf import convert  # type: ignore
            convert(str(docx_path), str(out))
            return out if out.exists() else None
        except Exception:
            return None
    return None
