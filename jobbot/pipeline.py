"""Search → filter → score → tailor, plus manual intake."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

import yaml

from . import ats, config
from .db import DB
from .filters import Filter
from .llm import LLMError
from .models import Job
from .render import render_cover_letter, render_resume, to_pdf
from .sources import run_all
from .sources.url import from_text, from_url
from .tailor import (FitAssessment, assess_fit, cover_letter_required, finalize, keyword_plan, master_as_text, resume_text, tailor,
                     verify)
from .text import detect_ats, slugify

log = logging.getLogger("jobbot")
AUTO_ATS = ("greenhouse", "lever", "ashby", "smartrecruiters")


# ------------------------------------------------------------------ search --
def search(db: DB, only: Optional[list[str]] = None) -> dict:
    cfg = config.search_config()
    flt = Filter(cfg)
    stats = {"seen": 0, "new": 0, "filtered": 0, "dupes": 0}
    discovered: dict[str, set] = {}
    for src, job in run_all(cfg, config.companies_config(), flt.title_ok, only=only):
        stats["seen"] += 1
        ats_name, slug, _ = detect_ats(job.apply_url or job.url)
        if ats_name in AUTO_ATS and slug:
            discovered.setdefault(ats_name, set()).add(slug)
        reason = flt.check(job)
        inserted, _ = db.upsert_job(job, status="filtered" if reason else "new", notes=reason or "")
        if not inserted:
            stats["dupes"] += 1
        elif reason:
            stats["filtered"] += 1
        else:
            stats["new"] += 1
            log.info("NEW  %s | %s [%s]", job.title, job.company, src)
    _save_discovered(discovered)
    return stats


def _save_discovered(found: dict[str, set]) -> None:
    if not found:
        return
    path = config.DATA_DIR / "discovered_companies.yaml"
    cur = config.load_yaml(path, {}) or {}
    for k, v in found.items():
        cur[k] = sorted(set(cur.get(k) or []) | v)
    path.write_text(yaml.safe_dump(cur, sort_keys=True))


# ------------------------------------------------------------------- score --
def score(db: DB, limit: Optional[int] = None, keys: Optional[list[str]] = None) -> int:
    cfg = config.search_config()
    lim = cfg.get("limits", {})
    min_fit = lim.get("min_fit_score", 6)
    limit = limit if limit is not None else lim.get("score_with_llm", 60)
    master = config.master_resume()
    eff = config.settings()["effort_score"]
    rows = [db.get(k) for k in keys] if keys else db.by_status("new", order="id DESC")[:limit]
    n = 0
    for row in rows:
        job = db.job(row)
        try:
            fit = assess_fit(job, master, effort=eff)
        except LLMError as e:
            log.error("scoring failed for #%s: %s", row["id"], e)
            if "authentication" in str(e).lower():
                raise
            continue
        data = json.loads(row["data"])
        data["fit"] = fit.model_dump()
        manual = job.source == "manual"
        status = "scored" if (fit.fit_score >= min_fit or manual) else "low_fit"
        db.update(row["key"], data=data, fit_score=fit.fit_score,
                  fit_reasons="; ".join(fit.reasons + [f"RED FLAG: {r}" for r in fit.red_flags]), status=status)
        log.info("FIT %2d  #%s %s | %s", fit.fit_score, row["id"], job.title, job.company)
        n += 1
    return n


# ------------------------------------------------------------------ tailor --
def packet_dir(row) -> Path:
    return config.OUTPUT_DIR / "applications" / f"{row['id']:04d}-{slugify(row['company'], 30)}-{slugify(row['title'], 40)}"


def tailor_job(db: DB, key, effort: Optional[str] = None) -> Path:
    row = db.get(key)
    if row is None:
        raise SystemExit(f"No job {key}")
    master = config.master_resume()
    st = config.settings()
    job = db.job(row)
    data = json.loads(row["data"])
    fit = FitAssessment(**data["fit"]) if data.get("fit") else None
    t, violations = tailor(job, master, fit, effort=effort or st["effort_tailor"])
    return save_packet(db, row["key"], t, fit, violations)


def save_packet(db: DB, key, t, fit: Optional[FitAssessment] = None, violations: Optional[list[str]] = None) -> Path:
    """Render and record an application packet from a tailored resume, however it
    was produced (the tailor, or a hand-edited tailored.json)."""
    row = db.get(key)
    master = config.master_resume()
    st = config.settings()
    job = db.job(row)
    data = json.loads(row["data"])
    if fit is not None:
        data["fit"] = fit.model_dump()
    violations = verify(t, master) if violations is None else violations
    kws, sup, unsup = keyword_plan(job, master, extra=fit.keywords if fit else None)
    before = ats.match(master_as_text(master), kws)
    text = resume_text(t, master)
    after = ats.match(text, kws)

    out = packet_dir(row)
    out.mkdir(parents=True, exist_ok=True)
    name = slugify(master.get("contact", {}).get("name", "Resume"), 40).replace("-", "_")
    resume_docx = render_resume(t, master, out / f"{name}_Resume.docx")
    cover_docx = None
    mode = str(st["cover_letter"]).lower()
    if mode in ("always", "true") or (mode == "auto" and cover_letter_required(job.description)):
        cover_docx = render_cover_letter(t.cover_letter, master, job.company, job.title, out / f"{name}_Cover_Letter.docx")
        (out / "cover_letter.txt").write_text(t.cover_letter)
    # Otherwise the letter text stays only in tailored.json; `jobbot apply`
    # renders it on the spot if a form turns out to require one.
    (out / "resume.txt").write_text(text)
    (out / "tailored.json").write_text(t.model_dump_json(indent=2))
    resume_pdf = to_pdf(resume_docx) if st["pdf"] else None
    if cover_docx and st["pdf"]:
        to_pdf(cover_docx)

    report = _report_md(job, row, fit, before, after, sup, unsup, t, violations, resume_pdf or resume_docx)
    (out / "README.md").write_text(report)

    data["ats"] = {"before": before.score, "after": after.score, "matched": after.matched,
                   "missing": after.missing, "violations": violations}
    db.update(row["key"], data=data, fit_score=fit.fit_score if fit else row["fit_score"],
              fit_reasons=("; ".join(fit.reasons + [f"RED FLAG: {r}" for r in fit.red_flags]) if fit else row["fit_reasons"]),
              ats_before=before.score, ats_after=after.score,
              resume_path=str(resume_pdf or resume_docx), cover_path=str(cover_docx or ""),
              packet_dir=str(out), status="tailored",
              notes=("NEEDS REVIEW: " + " | ".join(violations)) if violations else row["notes"])
    log.info("TAILORED #%s  ATS %s -> %s  %s", row["id"], before.summary(), after.summary(), out)
    return out


def tailor_batch(db: DB, limit: Optional[int] = None) -> list[Path]:
    lim = limit if limit is not None else config.search_config().get("limits", {}).get("tailor", 20)
    out = []
    for row in db.by_status("scored")[:lim]:
        try:
            out.append(tailor_job(db, row["key"]))
        except LLMError as e:
            log.error("tailoring failed for #%s: %s", row["id"], e)
    return out


def _report_md(job: Job, row, fit, before, after, sup, unsup, t, violations, resume_path) -> str:
    L = [f"# {job.title} at {job.company}", "",
         f"- **Job #:** {row['id']}   **Source:** {job.source}   **ATS:** {job.ats or 'unknown'}",
         f"- **Posting:** {job.url}", f"- **Apply:** {job.apply_url or job.url}",
         f"- **Location:** {job.location or 'n/a'}   **Salary:** {job.salary or 'n/a'}   **Posted:** {job.posted_at or 'n/a'}",
         f"- **Resume:** `{Path(resume_path).name}`", ""]
    if fit:
        L += [f"## Fit: {fit.fit_score}/10 ({fit.role_type}, {fit.seniority_match})", *[f"- {r}" for r in fit.reasons]]
        if fit.red_flags:
            L += ["", "**Red flags:**", *[f"- ⚠️ {r}" for r in fit.red_flags]]
        L.append("")
    title_hit = ats.title_in_resume(job.title, resume_text(t, config.master_resume()))
    L += [f"## ATS keyword match: {before.score:.0f}% → **{after.score:.0f}%**",
          f"- Exact job title in resume (recruiters search by title): {'yes ✓' if title_hit else 'no'}",
          f"- Matched: {', '.join(after.matched) or '-'}",
          f"- Still missing (supported by your background; consider adding to the master resume if true): "
          f"{', '.join(m for m in after.missing if m in [k.term for k in sup]) or '-'}",
          f"- Gaps (the job asks for these; your resume doesn't claim them): {', '.join(k.term for k in unsup) or '-'}", ""]
    if violations:
        L += ["## ⚠️ Review before sending", "The automatic truth check flagged:", *[f"- {v}" for v in violations], ""]
    L += ["## Requirements you don't show (prep an honest answer)", *([f"- {u}" for u in t.unsupported_requirements] or ["- none"]), "",
          "## Interview talking points", *[f"- {p}" for p in t.interview_prep], "",
          "## Job description", "", job.description]
    return "\n".join(L)


# ---------------------------------------------------------------- intake ----
def add_url(db: DB, url: str, process: bool = True) -> dict:
    job = from_url(url)
    return _add(db, job, process)


def add_text(db: DB, text: str, title: str = "", company: str = "", url: str = "", process: bool = True) -> dict:
    return _add(db, from_text(text, title, company, url), process)


def _add(db: DB, job: Job, process: bool) -> dict:
    flt = Filter(config.search_config())
    reason = flt.check(job, manual=True)
    inserted, row = db.upsert_job(job, status="new" if not reason else "filtered", notes=reason or "")
    if reason:
        log.warning("Note: %s (added anyway as 'filtered'; run `jobbot tailor %s` to force)", reason, row["id"])
    if process and not reason and row["status"] in ("new", "filtered"):
        score(db, keys=[row["key"]])
        tailor_job(db, row["key"])
    return dict(db.get(row["key"]))


def ingest_inbox(db: DB) -> int:
    """Process URLs pasted into inbox.txt (one per line), then clear them."""
    path = config.INBOX_FILE
    if not path.exists():
        return 0
    lines = path.read_text().splitlines()
    keep, n = [], 0
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            keep.append(line)
            continue
        try:
            add_url(db, s)
            n += 1
        except Exception as e:  # keep the line so you can see what failed
            log.error("inbox: %s -> %s", s, e)
            keep.append(f"# FAILED ({str(e)[:80]}): {s}")
    path.write_text("\n".join(keep) + ("\n" if keep else ""))
    return n
