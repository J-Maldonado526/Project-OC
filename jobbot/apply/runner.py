"""Open an application in a real browser, fill it, then either hand it to you
for a final check (default) or submit it (--auto, only when every required
field is filled confidently and there's no CAPTCHA)."""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field as dfield
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field as PField

from .. import config
from ..db import DB
from ..llm import LLMError, structured
from ..text import detect_ats
from .fields import (COLLECT_JS, CONSENT, Field, build_rules, pick_option, rule_answer)

log = logging.getLogger("jobbot")

AUTOFILL_ATS = {"greenhouse", "lever", "ashby", "smartrecruiters", "workable", "other", "himalayas", "remotive", "remoteok"}
MANUAL_ATS = {"linkedin", "indeed", "workday", "icims"}   # accounts/logins or terms that forbid bots
CONFIRM_RE = re.compile(r"thank you for (applying|your (application|interest))|application (has been )?(received|submitted)|"
                        r"we.ve received your application|successfully submitted|you.ve applied", re.I)
APPLY_BTN_RE = re.compile(r"^(apply( now| for this job| to this job)?|i.?m interested|start application)$", re.I)
SUBMIT_RE = re.compile(r"submit( application| your application)?|send application|^apply$", re.I)


class LLMAnswer(BaseModel):
    field_id: str
    answer: str = PField(description="The value to enter. For choice fields, copy one option exactly. Empty string if you cannot answer truthfully.")
    confident: bool = PField(description="False if this needs the candidate's own judgment or facts you don't have")


class LLMAnswers(BaseModel):
    answers: list[LLMAnswer]


@dataclass
class FillReport:
    filled: list[tuple[str, str, str]] = dfield(default_factory=list)   # (label, value, how)
    unfilled_required: list[str] = dfield(default_factory=list)
    unsure: list[str] = dfield(default_factory=list)
    captcha: bool = False
    url: str = ""

    def ready(self) -> bool:
        return not self.unfilled_required and not self.unsure and not self.captcha

    def print(self) -> None:
        print(f"\n  Form: {self.url}")
        for lbl, val, how in self.filled:
            print(f"   ✓ {lbl[:60]:<60} = {val[:50]!r}  [{how}]")
        for lbl in self.unsure:
            print(f"   ? {lbl[:60]:<60}   (AI answer; please check)")
        for lbl in self.unfilled_required:
            print(f"   ✗ {lbl[:60]:<60}   REQUIRED, NOT FILLED")
        if self.captcha:
            print("   ⚠ CAPTCHA detected; you need to solve it and submit")


class Applier:
    def __init__(self, db: DB, headless: bool = False):
        self.db = db
        self.headless = headless
        self.answers = config.answers()
        self.profile = config.master_resume()
        self.rules = build_rules(self.answers, self.profile)
        self._pw = None
        self.ctx = None

    # -- browser ------------------------------------------------------------
    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        kw = {"headless": self.headless, "viewport": {"width": 1280, "height": 900}}
        exe = config.settings()["browser_path"]
        if exe:
            kw["executable_path"] = exe
        # A persistent profile keeps cookies, so sites you log into stay logged in.
        self.ctx = self._pw.chromium.launch_persistent_context(str(config.ROOT / ".browser-profile"), **kw)
        return self

    def __exit__(self, *a):
        try:
            self.ctx and self.ctx.close()
        finally:
            self._pw and self._pw.stop()

    # -- main entry ---------------------------------------------------------
    def apply(self, key, auto: bool = False) -> str:
        row = self.db.get(key)
        if row is None:
            raise SystemExit(f"No job {key}")
        if not row["resume_path"] or not Path(row["resume_path"]).exists():
            raise SystemExit(f"Job #{row['id']} has no tailored resume yet. Run: jobbot tailor {row['id']}")
        job = self.db.job(row)
        url = job.apply_url or job.url
        ats = detect_ats(url)[0]
        print(f"\n=== #{row['id']}  {job.title} | {job.company}\n    {url}")

        page = self.ctx.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(2500)
        page = self._reach_form(page)
        ats = detect_ats(page.url)[0] if detect_ats(page.url)[0] != "other" else ats
        if ats in MANUAL_ATS:
            print(f"  {ats.title()} needs your account/login, so the bot won't submit here.\n"
                  f"  Your packet: {row['packet_dir']}\n  I'll fill what I can; finish in the browser.")
            auto = False
        packet = Path(row["packet_dir"]) if row["packet_dir"] else None
        report = self.fill(page, job, Path(row["resume_path"]), packet)
        report.print()

        if auto and report.ready():
            if self._submit(page):
                self.db.set_status(row["key"], "applied", "auto-submitted")
                print("  ✅ Submitted automatically.")
                page.close()
                return "applied"
            print("  Could not confirm submission; please check the browser.")
        return self._human_review(row, page)

    # -- navigation ---------------------------------------------------------
    def _reach_form(self, page):
        """From a job page (or an aggregator page) click through to the form."""
        for _ in range(3):
            if page.locator("input[type=file]").count() and page.locator("input[type=email], input[name*=email i]").count():
                return page
            btn = None
            for loc in (page.get_by_role("link", name=APPLY_BTN_RE), page.get_by_role("button", name=APPLY_BTN_RE)):
                if loc.count():
                    btn = loc.first
                    break
            if not btn:
                return page
            try:
                with self.ctx.expect_page(timeout=4000) as newp:
                    btn.click()
                page = newp.value
            except Exception:
                pass  # same-tab navigation or in-page form
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(2500)
        return page

    # -- filling ------------------------------------------------------------
    def collect(self, page) -> list[Field]:
        return [Field.from_js(d) for d in page.evaluate(COLLECT_JS)]

    def fill(self, page, job, resume: Path, packet: Optional[Path]) -> FillReport:
        rep = FillReport(url=page.url)
        cover_pdf = cover_docx = None
        if packet:
            cover_pdf = next(iter(packet.glob("*Cover_Letter.pdf")), None)
            cover_docx = next(iter(packet.glob("*Cover_Letter.docx")), None)
        cover_txt = (packet / "cover_letter.txt").read_text() if packet and (packet / "cover_letter.txt").exists() else ""

        fields = self.collect(page)
        # Upload the resume first: some forms parse it and prefill fields.
        for f in fields:
            if f.type != "file":
                continue
            target = None
            if re.search(r"cover", f.text):
                if not f.required:
                    continue  # optional cover letter: leave it empty
                if not (cover_pdf or cover_docx):
                    cover_pdf, cover_txt = self._make_cover(packet, job)
                target = cover_pdf or cover_docx
            elif re.search(r"resume|cv|attach|upload", f.text) or len([x for x in fields if x.type == "file"]) == 1:
                target = resume
            if target:
                try:
                    page.locator(f"[data-jb={f.id}]").set_input_files(str(target))
                    rep.filled.append((f.label or "file", target.name, "upload"))
                    page.wait_for_timeout(2500)
                except Exception as e:
                    log.debug("upload failed: %s", e)
        fields = self.collect(page)  # re-read; uploads can change the form

        unknown: list[Field] = []
        for f in fields:
            if f.type == "file":
                continue
            if f.type in ("text", "email", "tel", "url", "number", "textarea", "combobox", "select", "date") and f.value and f.type != "select":
                continue  # already filled (e.g. parsed from the resume)
            if f.type == "checkbox" and len(f.options) == 1 and CONSENT.search(f.label + " " + f.options[0]):
                self._set(page, f, f.options[0], rep, "consent")
                continue
            if f.type == "textarea" and re.search(r"cover letter", f.text):
                if f.required and not cover_txt:
                    _, cover_txt = self._make_cover(packet, job)
                if f.required and cover_txt:
                    self._set(page, f, cover_txt, rep, "cover letter")
                continue
            val = rule_answer(f, self.rules, self.answers)
            if val not in (None, ""):
                if f.options and pick_option(val, f.options) is None:
                    unknown.append(f)   # rule value doesn't fit the choices; let the AI map it
                    continue
                self._set(page, f, val, rep, "profile")
            elif f.required or f.type in ("select", "radio", "buttons", "textarea"):
                unknown.append(f)

        if unknown:
            self._llm_fill(page, job, unknown, rep)

        # Anything required still empty?
        for f in self.collect(page):
            if f.required and f.type not in ("file", "checkbox", "radio", "buttons") and not f.value:
                if not any(f.label == l for l, _, _ in rep.filled):
                    rep.unfilled_required.append(f.label or f.name)
        rep.captcha = self._captcha(page)
        return rep

    def _make_cover(self, packet: Optional[Path], job):
        """The form requires a cover letter: render the one drafted during tailoring."""
        if not packet or not (packet / "tailored.json").exists():
            return None, ""
        from ..render import render_cover_letter, to_pdf
        text = json.loads((packet / "tailored.json").read_text()).get("cover_letter", "")
        if not text:
            return None, ""
        name = next(iter(packet.glob("*_Resume.docx")), packet / "Resume.docx").name.replace("_Resume.docx", "")
        docx_path = render_cover_letter(text, self.profile, job.company, job.title, packet / f"{name}_Cover_Letter.docx")
        (packet / "cover_letter.txt").write_text(text)
        print("  ✉ This form requires a cover letter, so I attached the tailored one.")
        return (to_pdf(docx_path) or docx_path), text

    def _set(self, page, f: Field, value: str, rep: FillReport, how: str) -> bool:
        loc = page.locator(f"[data-jb={f.id}]")
        try:
            if f.type == "select":
                i = pick_option(value, f.options)
                if i is None:
                    return False
                loc.select_option(label=f.options[i])
                value = f.options[i]
            elif f.type in ("radio", "checkbox"):
                i = pick_option(value, f.options) if len(f.options) > 1 else 0
                if i is None:
                    return False
                page.locator(f"[data-jb={f.option_ids[i]}]").check(force=True)
                value = f.options[i]
            elif f.type == "buttons":
                i = pick_option(value, f.options)
                if i is None:
                    return False
                page.locator(f"[data-jb={f.option_ids[i]}]").click()
                value = f.options[i]
            elif f.type == "combobox":
                loc.click()
                loc.fill(value)
                page.wait_for_timeout(1200)
                opt = page.get_by_role("option").first
                if opt.count():
                    opt.click()
                else:
                    loc.press("Enter")
            else:
                loc.fill(value)
            rep.filled.append((f.label or f.name, value, how))
            return True
        except Exception as e:
            log.debug("fill failed for %s: %s", f.label, e)
            return False

    def _llm_fill(self, page, job, fields: list[Field], rep: FillReport) -> None:
        qs = [{"field_id": f.id, "question": f.label or f.name, "type": f.type, "required": f.required,
               "options": f.options} for f in fields]
        system = ("You fill job application questions for a candidate, truthfully and from the facts given. "
                  "Never invent experience, credentials or personal data. For yes/no eligibility questions use the "
                  "candidate's standard answers. For choice fields return one option copied exactly. For optional "
                  "fields you can't answer, return an empty string. For open questions (e.g. 'Why are you interested?') "
                  "write 2-4 specific, plain sentences grounded in the resume and the job, and mark confident=false so the "
                  "candidate reviews it.\n\nSTANDARD ANSWERS:\n" + json.dumps(self.answers, indent=1) +
                  "\n\nRESUME:\n" + json.dumps({k: v for k, v in self.profile.items() if k != "contact"})[:30000])
        user = (f"JOB: {job.title} at {job.company}\n{job.description[:6000]}\n\nQUESTIONS:\n{json.dumps(qs, indent=1)}")
        try:
            res = structured(system, user, LLMAnswers, effort="low", max_tokens=8000)
        except LLMError as e:
            log.warning("AI answers unavailable: %s", e)
            rep.unfilled_required += [f.label for f in fields if f.required]
            return
        by_id = {f.id: f for f in fields}
        for a in res.answers:
            f = by_id.get(a.field_id)
            if not f:
                continue
            if not a.answer:
                if f.required:
                    rep.unfilled_required.append(f.label or f.name)
                continue
            ok = self._set(page, f, a.answer, rep, "AI" if a.confident else "AI-check")
            if not ok and f.required:
                rep.unfilled_required.append(f.label or f.name)
            elif ok and not a.confident:
                rep.unsure.append(f.label or f.name)

    def _captcha(self, page) -> bool:
        for sel in ("iframe[src*='hcaptcha']", "iframe[src*='recaptcha'][title*='challenge' i]",
                    "iframe[title*='recaptcha' i]:not([src*='invisible'])", ".h-captcha", "iframe[src*='turnstile']"):
            loc = page.locator(sel)
            if loc.count() and loc.first.is_visible():
                return True
        return False

    def _submit(self, page) -> bool:
        btn = page.get_by_role("button", name=SUBMIT_RE)
        if not btn.count():
            btn = page.locator("button[type=submit], input[type=submit]")
        if not btn.count():
            return False
        btn.last.click()
        for _ in range(20):
            page.wait_for_timeout(1000)
            try:
                if CONFIRM_RE.search(page.inner_text("body")[:20000]) or re.search(r"confirm|thank|success", page.url, re.I):
                    return True
            except Exception:
                pass
        return False

    def _human_review(self, row, page) -> str:
        print("\n  👉 Check the form in the browser: fix anything marked ✗ or ?, solve any CAPTCHA, and click Submit.")
        while True:
            ans = input("  Done? [a]pplied / [s]kip / [m]anual later / [q]uit: ").strip().lower()[:1]
            if ans == "a":
                self.db.set_status(row["key"], "applied", "submitted after review")
                status = "applied"
                break
            if ans == "s":
                self.db.set_status(row["key"], "skipped")
                status = "skipped"
                break
            if ans == "m":
                self.db.set_status(row["key"], "manual")
                status = "manual"
                break
            if ans == "q":
                status = "quit"
                break
        try:
            page.close()
        except Exception:
            pass
        return status
