"""Convert an existing resume (.docx, .pdf or .txt) into profile/master_resume.yaml."""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from .llm import structured


class Bullet(BaseModel):
    id: str = Field(description="short unique slug, e.g. 'acme-uat'")
    text: str


class Role(BaseModel):
    id: str
    company: str
    via: str = Field(description="staffing agency if the role was through one, else empty string")
    title: str
    type: str = Field(description="'Contract' or empty string")
    start: str = Field(description="MM/YYYY")
    end: str = Field(description="MM/YYYY or 'Present'")
    bullets: list[Bullet]


class Education(BaseModel):
    degree: str
    school: str
    location: str
    date: str


class Contact(BaseModel):
    name: str
    location: str
    phone: str
    email: str
    linkedin: str


class SkillCategory(BaseModel):
    category: str
    items: list[str]


class Master(BaseModel):
    contact: Contact
    summary: str
    skills: list[SkillCategory]
    certifications: list[str]
    education: list[Education]
    languages: list[str]
    experience: list[Role]


def read_resume(path: Path) -> str:
    suf = path.suffix.lower()
    if suf == ".docx":
        import docx
        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for r in t.rows:
                parts += [c.text for c in r.cells]
        return "\n".join(x for x in parts if x.strip())
    if suf == ".pdf":
        from pypdf import PdfReader  # optional dependency
        return "\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)
    return path.read_text()


def import_resume(path: Path, out: Path) -> Path:
    text = read_resume(path)
    system = ("Convert the resume into structured data. Copy facts exactly: do not add, embellish or drop "
              "anything. Fix only obvious typos and grammar. Keep every bullet. Put each role (including separate "
              "titles at the same company) as its own entry, most recent first. Bullets in past tense, except the "
              "current role in present tense.")
    m = structured(system, text, Master, effort="medium", max_tokens=16000)
    d = m.model_dump()
    d["skills"] = {s["category"]: s["items"] for s in d["skills"]}
    d["extra_facts"] = []
    out.parent.mkdir(parents=True, exist_ok=True)
    header = ("# MASTER RESUME: the single source of truth for tailoring.\n"
              "# Review it, then add MORE true bullets and facts than fit on one page.\n")
    out.write_text(header + yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=110))
    return out
