"""Fit scoring, resume tailoring and truthfulness checks.

How the tailoring works:
  1. Pull weighted keywords from the job description (ats.py, plus the terms
     Claude extracts while scoring fit).
  2. Mark each keyword SUPPORTED (your master resume shows it) or UNSUPPORTED.
  3. Claude rewrites the summary, skills and bullets for this job. It may only
     pick, reorder and reword master-resume material, mirroring the job's
     wording for skills you really have. Every bullet must cite the master
     bullet(s) it came from.
  4. A deterministic check rejects invented numbers, unknown bullet sources and
     unsupported tools. Violations go back to Claude for one repair round; if
     any remain, the packet is flagged for your review.
"""
from __future__ import annotations

import json
import re
from typing import Optional

import yaml
from pydantic import BaseModel, Field

from . import ats
from .llm import structured
from .models import Job


# ---------------------------------------------------------------- schemas ---
class FitAssessment(BaseModel):
    fit_score: int = Field(description="1-10: how likely this candidate gets an interview for this job")
    role_type: str = Field(description="e.g. 'ServiceNow BSA', 'Product Owner', 'Generic BA', 'Developer (mislabeled)'")
    seniority_match: str = Field(description="'under-qualified', 'good match', or 'over-qualified'")
    reasons: list[str] = Field(description="2-4 short reasons for the score")
    red_flags: list[str] = Field(description="Dealbreakers: clearance, onsite, years required far above candidate, etc.")
    must_have_requirements: list[str] = Field(description="The 5-8 hard requirements of the job, in the job's words")
    keywords: list[str] = Field(description="10-25 hard-skill / tool / methodology / domain phrases an ATS would scan for, exactly as worded in the job")


class TailoredBullet(BaseModel):
    source_ids: list[str] = Field(description="ids of the master bullets (or 'fact:N' for extra_facts) this bullet is built from")
    text: str


class TailoredRole(BaseModel):
    role_id: str
    bullets: list[TailoredBullet]


class SkillGroup(BaseModel):
    category: str
    items: list[str]


class TailoredResume(BaseModel):
    headline: str = Field(description="2-4 specialty areas separated by ' · ', most relevant to this job, e.g. 'ServiceNow GRC/IRM · HRSD · Agile Delivery'. No job title (the candidate's real title is added automatically) and no certifications")
    summary: str = Field(description="3-4 sentence professional summary tailored to this job")
    skills: list[SkillGroup] = Field(description="3-5 groups, most relevant first, 4-9 items each")
    experience: list[TailoredRole] = Field(description="Every master role, same order as the master resume")
    keywords_used: list[str]
    unsupported_requirements: list[str] = Field(description="Job requirements the master resume cannot back up. Not claimed in the resume; listed for interview prep")
    cover_letter: str = Field(description="Cover letter body only (no address block, no signature), 3 short paragraphs, under 250 words")
    interview_prep: list[str] = Field(description="3-5 talking points that connect the candidate's real experience to this job's needs")


# ---------------------------------------------------------------- prompts ---
RULES = """You are an expert technical recruiter and resume writer who specializes in ServiceNow,
business systems analysis and product ownership roles. You tailor one candidate's resume to one
job so it (a) scores well with applicant tracking systems (Workday, Greenhouse, Lever, iCIMS,
Taleo) and (b) convinces the human recruiter and hiring manager who read it next.

The candidate's MASTER RESUME is below. It is the single source of truth.

TRUTHFULNESS RULES: these are absolute. A resume that overclaims gets the candidate rejected in
the interview, or fired later.
- Use only facts present in the master resume (bullets, skills, certifications, extra_facts).
- Never invent or inflate tools, modules, certifications, employers, job titles, dates, team
  sizes, metrics, percentages or dollar amounts. Every number in your output must appear in the
  cited source bullet(s).
- Never upgrade the candidate's part in the work: if the source says supported, assisted,
  contributed or participated, do not write led, drove, owned or managed.
- Job titles, companies and dates are rendered from the master resume; you do not output them.
- You MAY: reorder bullets; merge or split bullets; drop weak or irrelevant bullets; reword for
  clarity and impact; and swap in the job's exact terminology for something the candidate truly
  did (e.g. job says "requirements elicitation", master says "gather business requirements" →
  use "requirements elicitation"; job says "GRC", master says "IRM": both name the same
  ServiceNow product family, so use "IRM/GRC").
- Do NOT claim a keyword marked UNSUPPORTED. List those job requirements in
  unsupported_requirements instead.

ATS AND RECRUITER RULES
- Put the most important SUPPORTED keywords in the summary, skills and the first bullets of
  recent roles, phrased naturally. Use the exact phrasing from the job description, and spell out
  acronyms once where it helps, e.g. "HR Service Delivery (HRSD)". No keyword stuffing.
- Headline: only 2-4 specialty areas (the candidate's real job title is prefixed automatically).
  Never put the target job's title there. Lead with ServiceNow GRC/IRM when relevant.
- Certifications appear ONLY in the Certifications section. Never mention them in the headline,
  summary, skills, bullets or cover letter.
- Bullets: start with a strong past-tense verb (present tense for the current role), state what
  was done, how, and the result or purpose. 1-2 lines each. Keep numbers only where the source has them.
- Bullet budget: current/most recent two roles 4-6 bullets each; other roles 2-4; the oldest
  roles 1-3. Lead each role with its most job-relevant bullet. Keep the whole resume to 2 pages.
- Include every role from the master resume, in the same order, with at least one bullet.
- Skills: never list certifications there (they have their own section).
- Skills: group as the job would think about them (e.g. "ServiceNow", "Business Analysis",
  "Agile Delivery", "Tools"), most relevant group first. Use only skills from the master resume,
  worded as the job words them.
- Early-career Product Owner roles: emphasize backlog ownership, prioritization, Product Owner
  partnership, stakeholder alignment, and translating needs into user stories and acceptance criteria.
- Write like a person: no buzzword soup, no "results-driven", no em-dash chains, no first person
  in the resume itself.

COVER LETTER: specific to this company and role. Open with the role and one concrete reason the
candidate fits. Middle: 2 proof points from the master resume that map to the job's top needs.
Close briefly. Plain, confident, under 250 words, no clichés, no em-dashes.
"""

FIT_RULES = """You screen jobs for one candidate and predict how likely they are to land an
interview. The candidate is targeting REMOTE, US-based ServiceNow Business Systems Analyst /
Business Analyst roles and early-career Product Owner roles. Be calibrated and blunt:
- 9-10: near-perfect match (ServiceNow BA/BSA/PO, modules they have used, matching seniority).
- 7-8: strong match, minor gaps.
- 5-6: plausible but notable gaps (other platforms, mostly-technical role, seniority stretch).
- 1-4: poor fit (developer/architect role, clearance required, onsite, 10+ years required, a
  different domain entirely).
Extract the job's hard requirements and ATS keywords exactly as the job words them.

CANDIDATE MASTER RESUME:
"""


def _master_text(master: dict) -> str:
    """All resume material as one string, for support checks."""
    parts = [master.get("summary", "")]
    for cat, items in (master.get("skills") or {}).items():
        parts.append(f"{cat}: {', '.join(items)}")
    parts += [_s(c) for c in master.get("certifications") or []]
    for r in master.get("experience") or []:
        parts.append(f"{r.get('title','')} {r.get('company','')}")
        parts += [b["text"] for b in r.get("bullets") or []]
    parts += [str(f) for f in master.get("extra_facts") or []]
    return "\n".join(parts)


def _s(x) -> str:
    """YAML turns 'Cert: Name' into a dict; flatten it back to text."""
    if isinstance(x, dict):
        return "; ".join(f"{k}: {v}" for k, v in x.items())
    return str(x)


def _master_for_prompt(master: dict) -> str:
    m = {k: v for k, v in master.items() if k != "contact"}  # contact details are not needed by the model
    facts = m.get("extra_facts") or []
    if facts:
        m["extra_facts"] = {f"fact:{i}": f for i, f in enumerate(facts)}
    return yaml.safe_dump(m, sort_keys=False, allow_unicode=True, width=120)


# ---------------------------------------------------------------- scoring ---
def assess_fit(job: Job, master: dict, effort: str = "low") -> FitAssessment:
    system = FIT_RULES + _master_for_prompt(master)
    user = (f"JOB: {job.title} at {job.company}\nLocation: {job.location or 'n/a'} | Remote: {job.remote}"
            f" | Type: {job.employment_type or 'n/a'} | Salary: {job.salary or 'n/a'}\n\n"
            f"DESCRIPTION:\n{job.description[:20000]}")
    return structured(system, user, FitAssessment, effort=effort, max_tokens=8000)


# -------------------------------------------------------------- tailoring ---
def keyword_plan(job: Job, master: dict, extra: list[str] | None = None):
    kws = ats.extract_keywords(job.description + "\n" + job.title, extra=extra)
    mt = _master_text(master)
    supported = [k for k in kws if ats.has_term(k, mt)]
    unsupported = [k for k in kws if not ats.has_term(k, mt)]
    return kws, supported, unsupported


def tailor(job: Job, master: dict, fit: Optional[FitAssessment] = None,
           effort: str = "high", max_repairs: int = 1) -> tuple[TailoredResume, list[str]]:
    """Returns (tailored resume, remaining violations)."""
    kws, sup, unsup = keyword_plan(job, master, extra=fit.keywords if fit else None)
    system = RULES + "\nMASTER RESUME (YAML):\n" + _master_for_prompt(master)
    user = _tailor_request(job, fit, sup, unsup)
    result = structured(system, user, TailoredResume, effort=effort, max_tokens=24000)
    violations = verify(result, master)
    tries = 0
    while violations and tries < max_repairs:
        tries += 1
        fix = (user + "\n\nYOUR PREVIOUS DRAFT:\n" + result.model_dump_json(indent=1) +
               "\n\nIt broke these truthfulness or format rules. Return a corrected full draft that fixes "
               "every item (remove or reword the claim; never add new facts):\n- " + "\n- ".join(violations))
        result = structured(system, fix, TailoredResume, effort=effort, max_tokens=24000)
        violations = verify(result, master)
    finalize(result, job, master)
    return result, violations


_COVER_REQ = re.compile(
    r"cover letter (is |are )?(required|mandatory|must)|(must|please|required to|be sure to) (include|submit|attach|provide|upload)"
    r"[^.\n]{0,40}cover letter|(resume|cv) and (a )?cover letter|cover letter and (a )?(resume|cv)|"
    r"applications? without a cover letter|include a (brief |short )?cover letter", re.I)


def cover_letter_required(job_text: str) -> bool:
    """True if the posting asks for a cover letter. Optional upload boxes don't count."""
    return bool(_COVER_REQ.search(job_text or ""))


def finalize(t: TailoredResume, job: Job, master: dict) -> TailoredResume:
    """Apply the user's fixed preferences (skills order, no certifications in
    skills, headline title) to a tailored resume, however it was produced."""
    from .config import settings
    st = settings()
    apply_skill_prefs(t, st.get("skills_priority") or [], st.get("skills_exclude_certifications", True))
    title = st.get("headline_title") or _current_title(master)
    if st.get("headline_mode", "target") == "target":
        title = headline_title_for(job.title, st.get("headline_allowed_titles") or DEFAULT_ALLOWED_TITLES,
                                   _master_text(master)) or title
    t.headline = compose_headline(t.headline, title, st.get("skills_priority") or [])
    return t


# Title families the candidate can defend in an interview. A job title is
# mirrored in the headline only if it matches one of these.
DEFAULT_ALLOWED_TITLES = [
    r"business (systems )?analyst", r"\bbsa\b", r"\bba\b", r"systems analyst", r"product analyst",
    r"application analyst", r"functional analyst", r"platform analyst", r"process analyst",
]
_INFLATED = re.compile(r"\b(lead|principal|staff|manager|director|head|chief|architect|vp)\b", re.I)
_LEVEL = re.compile(r"\b(i{1,3}|iv|v|[1-5]|level \d|mid|jr\.?|junior|associate)\b", re.I)


_CORE_WORDS = {"senior", "business", "systems", "system", "analyst", "analysts", "bsa", "ba", "product", "application",
               "functional", "platform", "process", "it", "technical", "servicenow", "solution", "solutions"}


def headline_title_for(job_title: str, allowed: list[str], master_text: str = "") -> str:
    """A cleaned version of the job's title to use as the headline, or '' if it
    isn't a title family the candidate has held or if it implies a higher level."""
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", job_title)                  # (Remote), (Contract), [req]
    t = re.split(r"\s+[-–|/]\s+|,\s", t)[0]                         # drop "- Central", ", AI & Automation"
    t = re.sub(r"^\s*\d+\s*[-–]?\s*", "", t)                         # leading req numbers
    t = re.sub(r"\bsr\.?(?=\s)", "Senior", t, flags=re.I)
    t = re.sub(r"\bremote\b", " ", t, flags=re.I)
    if _INFLATED.search(t):
        return ""
    t = _LEVEL.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip(" -–,")
    if master_text:  # drop qualifiers (Insurance, Migration...) the resume can't back up
        mt = master_text.lower()
        t = " ".join(w for w in t.split() if w.lower() in _CORE_WORDS or
                     re.search(r"(?<![a-z0-9])" + re.escape(w.lower()) + r"(?![a-z0-9])", mt))
    if not t or not any(re.search(p, t, re.I) for p in allowed):
        return ""
    small = {"and", "of", "for", "the", "to", "in"}
    words = t.split()
    return " ".join(w if (w.isupper() or any(c.isupper() for c in w[1:])) else
                    (w.lower() if i and w.lower() in small else w[0].upper() + w[1:]) for i, w in enumerate(words))


def _current_title(master: dict) -> str:
    roles = master.get("experience") or [{}]
    return roles[0].get("title", "")


def compose_headline(focus: str, title: str, priority: list[str]) -> str:
    """'<your real title> | <specialties>', specialties ordered by priority, no
    certifications, and never a second job title from the model."""
    focus = focus.split("|")[-1] if "|" in focus else focus
    parts = [p.strip() for p in re.split(r"\s*[·•,]\s*", focus) if p.strip() and not _CERT.search(p)]
    parts = sorted(parts, key=lambda p: _rank(p, priority))[:4]
    return f"{title} | {' · '.join(parts)}" if parts else title


def _rank(item: str, priority: list[str]) -> int:
    for i, term in enumerate(priority):
        if re.search(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])", item.lower()):
            return i
    return len(priority)


_CERT = re.compile(r"certif|\bcsa\b|\bcis-|micro-cred", re.I)


def apply_skill_prefs(t: "TailoredResume", priority: list[str], drop_certs: bool = True) -> None:
    """Enforce the user's skills-section preferences after the model writes it:
    drop certifications, and put items naming earlier `priority` terms first
    (stable, so the model's order is kept otherwise)."""
    rank = lambda item: _rank(item, priority)
    groups = []
    for g in t.skills:
        items = [x for x in g.items if not (drop_certs and _CERT.search(x))]
        g.items = sorted(items, key=rank)
        if g.items:
            groups.append(g)
    # the group holding the top-priority skill (e.g. GRC/IRM) comes first
    t.skills = sorted(groups, key=lambda g: min(rank(x) for x in g.items))


def _tailor_request(job: Job, fit: Optional[FitAssessment], sup, unsup) -> str:
    s = [f"TARGET JOB: {job.title} at {job.company}",
         f"Location: {job.location or 'n/a'} | Type: {job.employment_type or 'n/a'}"]
    if fit:
        s.append("Hard requirements: " + "; ".join(fit.must_have_requirements))
    s.append("\nSUPPORTED KEYWORDS (most important first; work these in naturally, in the job's wording):\n"
             + ", ".join(k.term for k in sup))
    s.append("\nUNSUPPORTED KEYWORDS (the master resume does not show these, so do not claim them):\n"
             + (", ".join(k.term for k in unsup) or "(none)"))
    s.append(f"\nJOB DESCRIPTION:\n{job.description[:25000]}")
    return "\n".join(s)


# ------------------------------------------------------------ verification --
_NUM = re.compile(r"(?<![\w.])(\$?\d[\d,]*(?:\.\d+)?\s?(?:%|k|K|\+)?)")


def _nums(text: str) -> set[str]:
    out = set()
    for n in _NUM.findall(text):
        n = n.replace(",", "").replace(" ", "").lower().rstrip("+")
        out.add(n.lstrip("$"))
    return out


def verify(t: TailoredResume, master: dict) -> list[str]:
    """Deterministic truthfulness checks. Returns a list of violations."""
    v: list[str] = []
    roles = {r["id"]: r for r in master.get("experience") or []}
    bullets = {b["id"]: b["text"] for r in roles.values() for b in r.get("bullets") or []}
    facts = {f"fact:{i}": str(f) for i, f in enumerate(master.get("extra_facts") or [])}
    sources = {**bullets, **facts}
    mtext = _master_text(master)
    mtext_l = mtext.lower()

    out_ids = [r.role_id for r in t.experience]
    for rid in roles:
        if rid not in out_ids:
            v.append(f"Role '{rid}' is missing; include every role with at least one bullet.")
    for r in t.experience:
        if r.role_id not in roles:
            v.append(f"Unknown role_id '{r.role_id}'.")
            continue
        if not r.bullets:
            v.append(f"Role '{r.role_id}' has no bullets.")
        for b in r.bullets:
            bad = [s for s in b.source_ids if s not in sources]
            if bad or not b.source_ids:
                v.append(f"Bullet cites unknown sources {bad or '(none)'}: \"{b.text[:80]}\"")
                continue
            src = " ".join(sources[s] for s in b.source_ids)
            strong_out = set(_STRONG.findall(b.text.lower()))
            if strong_out and not _STRONG.search(src.lower()):
                v.append(f"Bullet upgrades the candidate's role ({', '.join(sorted(strong_out))}) beyond its "
                         f"source, which says supported/participated: \"{b.text[:80]}\"")
            extra_nums = _nums(b.text) - _nums(src)
            if extra_nums:
                v.append(f"Bullet has numbers not in its sources {sorted(extra_nums)}: \"{b.text[:90]}\"")
    # Unsupported lexicon terms anywhere in the generated resume text.
    gen = "\n".join([t.headline, t.summary] + [", ".join(g.items) for g in t.skills] +
                    [b.text for r in t.experience for b in r.bullets])
    for canon in ats.LEXICON:
        kw = ats.Keyword(canon, 1, ats.LEXICON[canon])
        if ats.has_term(kw, gen) and not ats.has_term(kw, mtext):
            v.append(f"Claims '{canon}', which the master resume does not support.")
    # Skill items should be traceable to the master resume.
    for g in t.skills:
        for item in g.items:
            words = [w for w in re.findall(r"[a-z0-9+#/]+", item.lower()) if len(w) > 2 and w not in _STOP]
            if words and sum(w in mtext_l for w in words) / len(words) < 0.6:
                v.append(f"Skill '{item}' is not clearly backed by the master resume.")
    for where, text in (("headline", t.headline), ("summary", t.summary), ("cover letter", t.cover_letter),
                        ("bullets", " ".join(b.text for r in t.experience for b in r.bullets))):
        if _CERT.search(text):
            v.append(f"The {where} mentions a certification; certifications belong only in the Certifications section.")
    if len(t.cover_letter.split()) > 320:
        v.append("Cover letter is over 300 words; tighten it.")
    return v


_STRONG = re.compile(r"\b(led|lead|leads|leading|drove|drive|drives|owned|own|owns|spearheaded|directed|headed|"
                     r"managed|manage|manages|championed|architected)\b")

_STOP = {"and", "the", "for", "with", "management", "design", "process", "processes", "development",
         "support", "analysis", "planning", "platform", "systems", "system", "tools", "data"}


# --------------------------------------------------------------- rendering --
def resume_text(t: TailoredResume, master: dict) -> str:
    """Plain-text rendering, used for ATS scoring and paste-in forms."""
    c = master.get("contact", {})
    lines = [c.get("name", ""), " | ".join(x for x in (c.get("location"), c.get("phone"), c.get("email"), c.get("linkedin")) if x),
             t.headline, "", "PROFESSIONAL SUMMARY", t.summary, "", "SKILLS"]
    lines += [f"{g.category}: {', '.join(g.items)}" for g in t.skills]
    lines += ["", "PROFESSIONAL EXPERIENCE"]
    roles = {r["id"]: r for r in master.get("experience") or []}
    for tr in t.experience:
        r = roles.get(tr.role_id)
        if not r:
            continue
        lines.append(role_header(r))
        if r.get("note"):
            lines.append(r["note"])
        lines += [f"• {b.text}" for b in tr.bullets]
        lines.append("")
    lines.append("EDUCATION")
    lines += [f"{e['degree']}, {e['school']}, {e.get('location','')} ({e.get('date','')})" for e in master.get("education") or []]
    lines += ["", "CERTIFICATIONS"] + [_s(c) for c in master.get("certifications") or []]
    return "\n".join(lines)


def master_as_text(master: dict) -> str:
    """The untailored master resume as text, for the 'before' ATS score."""
    lines = [master.get("summary", "")]
    for cat, items in (master.get("skills") or {}).items():
        lines.append(f"{cat}: {', '.join(items)}")
    for r in master.get("experience") or []:
        lines.append(role_header(r))
        lines += [b["text"] for b in r.get("bullets") or []]
    lines += [_s(c) for c in master.get("certifications") or []]
    return "\n".join(lines)


def role_header(r: dict) -> str:
    co = r["company"] + (f" (via {r['via']})" if r.get("via") else "")
    typ = f" ({r['type']})" if r.get("type") else ""
    return f"{r['title']}{typ} | {co} | {r.get('start','')} – {r.get('end','')}"


def dump(t: TailoredResume) -> str:
    return json.dumps(t.model_dump(), indent=2)
