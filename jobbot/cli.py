"""jobbot command line.

  jobbot run                      find new jobs, score them, tailor the best (no applying)
  jobbot add <url> [<url>...]     a job YOU found: fetch, score and tailor it now
  jobbot apply --next 10          go through tailored jobs: fill each form, you approve
  jobbot list / show / mark       track the pipeline
  jobbot dashboard                build output/dashboard.html
"""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
from pathlib import Path

from . import config


def _db():
    from .db import DB
    return DB()


def cmd_init(a):
    config.ensure_dirs()
    if not config.PROFILE_DIR.exists():
        shutil.copytree(config.ROOT / "profile.example", config.PROFILE_DIR)
        print(f"Created {config.PROFILE_DIR}/ from the example. Fill it in, or run `jobbot import-resume`.")
    env = config.ROOT / ".env"
    if not env.exists():
        env.write_text("# Secrets (gitignored)\n# ANTHROPIC_API_KEY=sk-ant-...   (or run `ant auth login` instead)\n"
                       "# ADZUNA_APP_ID=\n# ADZUNA_APP_KEY=\n# RAPIDAPI_KEY=\n")
        print("Created .env for API keys.")
    if not config.INBOX_FILE.exists():
        config.INBOX_FILE.write_text("# Paste job URLs here, one per line. `jobbot run` processes and clears them.\n")
        print("Created inbox.txt.")
    cmd_doctor(a)


def cmd_doctor(a):
    ok = lambda b: "✓" if b else "✗"
    print(f"{ok((config.PROFILE_DIR / 'master_resume.yaml').exists())} profile/master_resume.yaml")
    print(f"{ok((config.PROFILE_DIR / 'answers.yaml').exists())} profile/answers.yaml")
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")) or \
        Path.home().joinpath(".config/anthropic").exists()
    print(f"{ok(has_key)} Claude API credentials (ANTHROPIC_API_KEY or `ant auth login`)")
    print(f"{ok(os.environ.get('RAPIDAPI_KEY'))} RAPIDAPI_KEY (optional: LinkedIn/Indeed/Glassdoor via JSearch)")
    print(f"{ok(os.environ.get('ADZUNA_APP_ID'))} ADZUNA_APP_ID/KEY (optional)")
    from .render import _soffice
    print(f"{ok(_soffice())} LibreOffice for PDF export (optional; DOCX always works)")
    try:
        import playwright  # noqa
        print("✓ playwright installed (run `playwright install chromium` once)")
    except ImportError:
        print("✗ playwright not installed: pip install playwright && playwright install chromium")


def cmd_import(a):
    from .importer import import_resume
    out = config.PROFILE_DIR / "master_resume.yaml"
    if out.exists() and not a.force:
        raise SystemExit(f"{out} exists; pass --force to overwrite.")
    import_resume(Path(a.file), out)
    print(f"Wrote {out}. Review it, then add extra true bullets and facts.")


def cmd_search(a):
    from .pipeline import search
    s = search(_db(), only=a.source)
    print(f"Seen {s['seen']} | new {s['new']} | filtered out {s['filtered']} | already known {s['dupes']}")


def cmd_score(a):
    from .pipeline import score
    print(f"Scored {score(_db(), limit=a.limit)} jobs.")


def cmd_tailor(a):
    from .pipeline import tailor_batch, tailor_job
    db = _db()
    if a.ids:
        for i in a.ids:
            row = db.get(i)
            if row and not row["fit_score"] and not a.no_score:
                from .pipeline import score
                score(db, keys=[row["key"]])
            print(tailor_job(db, i))
    else:
        for p in tailor_batch(db, limit=a.limit):
            print(p)


def cmd_run(a):
    from . import report
    from .pipeline import ingest_inbox, score, search, tailor_batch
    db = _db()
    n = ingest_inbox(db)
    if n:
        print(f"Inbox: processed {n} URL(s).")
    s = search(db)
    print(f"Search: seen {s['seen']} | new {s['new']} | filtered {s['filtered']} | known {s['dupes']}")
    if not a.no_ai:
        print(f"Scored {score(db)} jobs.")
        done = tailor_batch(db, limit=a.tailor)
        print(f"Tailored {len(done)} applications.")
    p = report.build(db)
    print(f"\nDashboard: {p}\nNext: `jobbot list --status tailored` then `jobbot apply --next 10`")


def cmd_add(a):
    from .pipeline import add_text, add_url
    db = _db()
    if a.text:
        row = add_text(db, Path(a.text).read_text(), title=a.title or "", company=a.company or "",
                       url=a.url or "", process=not a.no_process)
        _print_row(row)
    for u in a.urls:
        try:
            _print_row(add_url(db, u, process=not a.no_process))
        except Exception as e:
            print(f"✗ {u}: {e}")


def _print_row(r):
    ats = f"ATS {r['ats_before']:.0f}%→{r['ats_after']:.0f}%" if r.get("ats_after") is not None else ""
    print(f"#{r['id']} [{r['status']}] {r['title']} | {r['company']}  fit={r.get('fit_score')} {ats}")
    if r.get("packet_dir"):
        print(f"   packet: {r['packet_dir']}")


def cmd_list(a):
    db = _db()
    rows = db.by_status(*a.status) if a.status else db.all()
    for r in rows[: a.limit]:
        fit = "" if r["fit_score"] is None else f"{int(r['fit_score']):>2}"
        ats = "" if r["ats_after"] is None else f"{r['ats_after']:.0f}%"
        print(f"#{r['id']:<4} {r['status']:<9} {fit:>2} {ats:>4}  {r['title'][:55]:<55} | {r['company'][:28]}")
    print(f"\n{db.counts()}")


def cmd_show(a):
    import json
    db = _db()
    r = db.get(a.id)
    if not r:
        raise SystemExit("not found")
    d = json.loads(r["data"])
    print(f"#{r['id']} {r['title']} | {r['company']}  [{r['status']}]\n{d.get('url')}\napply: {d.get('apply_url')}")
    print(f"fit: {r['fit_score']}  {r['fit_reasons'] or ''}\nATS: {r['ats_before']} -> {r['ats_after']}\nnotes: {r['notes']}")
    if r["packet_dir"]:
        print(f"packet: {r['packet_dir']}")
    for e in db.events(r["key"]):
        print(f"  {e['at']}  {e['status']}  {e['note'] or ''}")


def cmd_mark(a):
    db = _db()
    r = db.get(a.id)
    if not r:
        raise SystemExit("not found")
    db.set_status(r["key"], a.status, a.note or "")
    print(f"#{r['id']} -> {a.status}")


def cmd_apply(a):
    from .apply.runner import Applier
    db = _db()
    keys = [db.get(i)["key"] for i in a.ids] if a.ids else [r["key"] for r in db.by_status("tailored")[: a.next]]
    if not keys:
        print("Nothing to apply to. Run `jobbot run` or `jobbot add <url>` first.")
        return
    with Applier(db, headless=a.headless) as ap:
        for k in keys:
            try:
                if ap.apply(k, auto=a.auto) == "quit":
                    break
            except KeyboardInterrupt:
                break
            except Exception as e:
                print(f"  ✗ error: {e}")
    from . import report
    report.build(db)


def cmd_dashboard(a):
    from . import report
    print(report.build(_db()))


def cmd_discover(a):
    from .sources.base import get, get_json
    for slug in a.slugs:
        hits = []
        if get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs").status_code == 200:
            hits.append("greenhouse")
        if isinstance(get_json(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json", "limit": 1}), list):
            hits.append("lever")
        if get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}").status_code == 200:
            hits.append("ashby")
        sr = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"limit": 1}) or {}
        if sr.get("totalFound"):
            hits.append("smartrecruiters")
        print(f"{slug}: {', '.join(hits) or 'not found on Greenhouse/Lever/Ashby/SmartRecruiters'}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="jobbot", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create profile/, .env and inbox.txt").set_defaults(fn=cmd_init)
    sub.add_parser("doctor", help="check setup").set_defaults(fn=cmd_doctor)
    s = sub.add_parser("import-resume", help="build profile/master_resume.yaml from a .docx/.pdf/.txt resume")
    s.add_argument("file")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("search", help="pull new jobs from all sources (no AI)")
    s.add_argument("--source", nargs="*", help="limit to sources, e.g. himalayas company_boards")
    s.set_defaults(fn=cmd_search)
    s = sub.add_parser("score", help="AI fit-score new jobs")
    s.add_argument("--limit", type=int)
    s.set_defaults(fn=cmd_score)
    s = sub.add_parser("tailor", help="tailor resume + cover letter (given IDs, or top scored jobs)")
    s.add_argument("ids", nargs="*")
    s.add_argument("--limit", type=int)
    s.add_argument("--no-score", action="store_true")
    s.set_defaults(fn=cmd_tailor)
    s = sub.add_parser("run", help="inbox + search + score + tailor + dashboard")
    s.add_argument("--tailor", type=int, help="max applications to tailor this run")
    s.add_argument("--no-ai", action="store_true", help="search only")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("add", help="add job(s) you found: URL(s) or --text file")
    s.add_argument("urls", nargs="*")
    s.add_argument("--text", help="file containing a pasted job description")
    s.add_argument("--title"), s.add_argument("--company"), s.add_argument("--url")
    s.add_argument("--no-process", action="store_true", help="just save it; don't score/tailor yet")
    s.set_defaults(fn=cmd_add)

    s = sub.add_parser("list", help="list jobs")
    s.add_argument("--status", nargs="*")
    s.add_argument("--limit", type=int, default=100)
    s.set_defaults(fn=cmd_list)
    s = sub.add_parser("show", help="details for one job")
    s.add_argument("id")
    s.set_defaults(fn=cmd_show)
    s = sub.add_parser("mark", help="update status: applied, interview, offer, rejected, skipped, closed")
    s.add_argument("id"), s.add_argument("status")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_mark)

    s = sub.add_parser("apply", help="fill applications in a browser")
    s.add_argument("ids", nargs="*")
    s.add_argument("--next", type=int, default=10, help="how many tailored jobs to work through")
    s.add_argument("--auto", action="store_true", help="submit without review when the form is fully and confidently filled")
    s.add_argument("--headless", action="store_true")
    s.set_defaults(fn=cmd_apply)

    sub.add_parser("dashboard", help="write output/dashboard.html").set_defaults(fn=cmd_dashboard)
    s = sub.add_parser("discover", help="check which ATS a company uses")
    s.add_argument("slugs", nargs="+")
    s.set_defaults(fn=cmd_discover)

    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
