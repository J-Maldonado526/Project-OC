"""Read the fields of an application form and decide what to put in each.

Works from the field *labels* (the text a person reads) instead of
site-specific selectors, so the same code handles Greenhouse, Lever, Ashby
and most other forms, and keeps working when a site changes its markup."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

# JavaScript run in the page: tag each visible control with data-jb and return
# its label, type, options and required flag. Radios and checkboxes sharing a
# name are grouped into one question. Ashby-style Yes/No *buttons* are
# reported as a 'buttons' field.
COLLECT_JS = r"""
() => {
  const vis = el => {
    if (!el) return false;
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return (r.width > 0 && r.height > 0) || el.type === 'file';
  };
  const clean = t => (t || '').replace(/\s+/g, ' ').replace(/\*\s*$/, '').trim();
  const textOf = el => el ? clean(el.innerText || el.textContent) : '';
  const labelFor = el => {
    if (el.getAttribute('aria-label')) return clean(el.getAttribute('aria-label'));
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const t = lb.split(/\s+/).map(i => textOf(document.getElementById(i))).join(' '); if (t) return clean(t); }
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l && textOf(l)) return textOf(l); }
    const wrap = el.closest('label'); if (wrap && textOf(wrap)) return textOf(wrap);
    // walk up to a container that has a label/legend/question text
    let p = el.parentElement;
    for (let i = 0; i < 6 && p; i++, p = p.parentElement) {
      const l = p.querySelector(':scope > label, :scope > legend, :scope > .label, :scope > [class*="label"], :scope > [class*="question"], :scope > div > label');
      if (l && textOf(l) && !l.contains(el)) return textOf(l);
    }
    return clean(el.getAttribute('placeholder') || el.name || el.id || '');
  };
  const groupLabel = el => {
    const fs = el.closest('fieldset');
    if (fs) { const lg = fs.querySelector('legend'); if (lg && textOf(lg)) return textOf(lg); }
    let p = el.parentElement;
    for (let i = 0; i < 7 && p; i++, p = p.parentElement) {
      if (p.querySelectorAll('input[type=radio],input[type=checkbox]').length > 1 || i > 2) {
        const l = p.querySelector(':scope > label, :scope > legend, :scope > div > label, :scope > [class*="label"], :scope > [class*="question"], :scope > p, :scope > span');
        if (l && !l.contains(el) && textOf(l)) return textOf(l);
      }
    }
    return labelFor(el);
  };
  const required = el => el.required || el.getAttribute('aria-required') === 'true' ||
      /\*\s*$/.test((labelRaw(el) || '')) ;
  const labelRaw = el => {
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) return l.innerText; }
    const w = el.closest('label'); if (w) return w.innerText;
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const l = p.querySelector(':scope > label, :scope > legend'); if (l) return l.innerText;
    }
    return '';
  };
  const out = []; let n = 0; const groups = {};
  const root = document;
  root.querySelectorAll('input, select, textarea').forEach(el => {
    const type = (el.tagName === 'SELECT') ? 'select' : (el.tagName === 'TEXTAREA' ? 'textarea' : (el.type || 'text').toLowerCase());
    if (['hidden','submit','button','image','reset','search'].includes(type)) return;
    if (!vis(el) && type !== 'file') return;
    if (type === 'radio' || type === 'checkbox') {
      const gname = el.name || el.id;
      const optLabel = (el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`)) ? textOf(document.querySelector(`label[for="${CSS.escape(el.id)}"]`)) : (el.closest('label') ? textOf(el.closest('label')) : clean(el.value));
      const id = 'jb' + (n++); el.setAttribute('data-jb', id);
      if (!groups[gname]) {
        groups[gname] = {id: 'g_' + id, type, name: gname, label: groupLabel(el), required: required(el), options: [], option_ids: [], value: ''};
        out.push(groups[gname]);
      }
      groups[gname].options.push(optLabel);
      groups[gname].option_ids.push(id);
      if (el.required) groups[gname].required = true;
      return;
    }
    const id = 'jb' + (n++); el.setAttribute('data-jb', id);
    const f = {id, type, name: el.name || '', html_id: el.id || '', label: labelFor(el), required: required(el),
               options: [], value: (type === 'file') ? '' : (el.value || ''),
               role: el.getAttribute('role') || '', accept: el.getAttribute('accept') || ''};
    if (type === 'select') f.options = Array.from(el.options).map(o => clean(o.text)).filter(t => t);
    if (el.getAttribute('role') === 'combobox' || el.getAttribute('aria-autocomplete')) f.type = 'combobox';
    out.push(f);
  });
  // Yes/No style button groups (Ashby)
  root.querySelectorAll('[class*="yesno"], [class*="YesNo"], div:has(> button + button)').forEach(box => {
    const btns = Array.from(box.querySelectorAll(':scope > button')).filter(vis);
    if (btns.length < 2 || btns.length > 6 || box.closest('nav')) return;
    const texts = btns.map(textOf);
    if (!texts.every(t => t && t.length < 40)) return;
    const id = 'jb' + (n++); box.setAttribute('data-jb', id);
    btns.forEach((b, i) => b.setAttribute('data-jb', id + '_' + i));
    let lbl = ''; let p = box.parentElement;
    for (let i = 0; i < 4 && p && !lbl; i++, p = p.parentElement) {
      const l = p.querySelector(':scope > label, :scope > legend, :scope > [class*="label"], :scope > [class*="question"]');
      if (l && !l.contains(box)) lbl = textOf(l);
    }
    out.push({id, type: 'buttons', label: lbl, required: /\*/.test(lbl), options: texts,
              option_ids: btns.map((b, i) => id + '_' + i), value: ''});
  });
  return out;
}
"""


@dataclass
class Field:
    id: str
    type: str
    label: str
    required: bool = False
    options: list[str] = field(default_factory=list)
    option_ids: list[str] = field(default_factory=list)
    name: str = ""
    html_id: str = ""
    value: str = ""
    accept: str = ""
    role: str = ""

    @classmethod
    def from_js(cls, d: dict) -> "Field":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    @property
    def text(self) -> str:
        return f"{self.label} {self.name} {self.html_id}".lower()


# ------------------------------------------------------------ answer rules --
# (regex on label/name, answer key or callable). First match wins, so the
# more specific rules come first.
def _years(a, key):
    return lambda: a.get(key) or a.get("years_experience", "")


def build_rules(a: dict, profile: dict) -> list[tuple[re.Pattern, object]]:
    c = profile.get("contact", {})
    roles = profile.get("experience") or [{}]
    full = f"{a.get('first_name','')} {a.get('last_name','')}".strip()
    location = ", ".join(x for x in (a.get("city"), a.get("state"), a.get("country")) if x)
    R = lambda p: re.compile(p, re.I)
    return [
        (R(r"preferred (first )?name|nickname"), a.get("preferred_name") or a.get("first_name")),
        (R(r"first[ _-]?name|given name|\bfname\b"), a.get("first_name")),
        (R(r"last[ _-]?name|surname|family name|\blname\b"), a.get("last_name")),
        (R(r"^(full )?name\b|\bfull name|your name|legal name|^name$"), full),
        (R(r"e-?mail"), a.get("email") or c.get("email")),
        (R(r"phone|mobile|cell"), a.get("phone") or c.get("phone")),
        (R(r"linkedin"), a.get("linkedin")),
        (R(r"github"), a.get("github")),
        (R(r"website|portfolio|personal (site|url)|other url|\burls?\b"), a.get("website") or a.get("linkedin")),
        (R(r"zip|postal"), a.get("zip")),
        (R(r"\bcity\b"), a.get("city")),
        (R(r"^state\b|^state ?/ ?province|^province|^region$|state of residence"), a.get("state")),
        (R(r"^country|country of residence|which country|current country"), a.get("country")),
        (R(r"\blocation\b|where are you (located|based)|current address|address"), location),
        (R(r"current (company|employer)|^company$|\borg\b|organization"), roles[0].get("company", "")),
        (R(r"current (job )?title|current role|current position"), roles[0].get("title", "")),
        (R(r"sponsor"), a.get("require_sponsorship")),
        (R(r"(legally )?authori[sz]ed to work|eligible to work|right to work|work authori[sz]ation"), a.get("work_authorized_us")),
        (R(r"relocat"), a.get("willing_to_relocate")),
        (R(r"hybrid|on-?site|in[- ]office|commut"), a.get("open_to_hybrid")),
        (R(r"\bremote\b"), a.get("open_to_remote")),
        (R(r"contract|c2c|corp[- ]to[- ]corp|1099|w-?2"), a.get("open_to_contract")),
        (R(r"hourly|per hour|\brate\b"), a.get("desired_hourly_rate")),
        (R(r"salary|compensation|pay (expectation|requirement)|desired pay"), "__salary__"),
        (R(r"years.*servicenow|servicenow.*years"), _years(a, "years_servicenow")),
        (R(r"years.*business (systems )?analy|business analy.*years"), _years(a, "years_business_analysis")),
        (R(r"how many years|years of (professional |relevant )?experience"), a.get("years_experience")),
        (R(r"notice period"), a.get("notice_period")),
        (R(r"start date|when can you start|available to start|earliest"), a.get("earliest_start")),
        (R(r"how did you (hear|find|learn)|referr?al source|^source$"), a.get("how_did_you_hear")),
        (R(r"18 (years|or older)|at least 18|of legal age"), a.get("over_18")),
        (R(r"background (check|screen)"), a.get("background_check_ok")),
        (R(r"drug"), a.get("drug_test_ok")),
        (R(r"clearance"), a.get("security_clearance")),
        (R(r"non-?compete|employment agreement|post-employment restriction|restrictive covenant"), a.get("non_compete")),
        (R(r"(previously|ever) (been )?(employed|worked)|former employee|worked (here|for us)"), a.get("previously_employed_here")),
        (R(r"highest (level of )?education|degree"), a.get("highest_education")),
        (R(r"languages? (do you )?speak|languages"), a.get("languages")),
        (R(r"hispanic|latin[oa]"), a.get("hispanic_latino")),
        (R(r"gender|sex\b"), a.get("gender")),
        (R(r"race|ethnic"), a.get("race")),
        (R(r"veteran"), a.get("veteran")),
        (R(r"disabilit"), a.get("disability")),
        (R(r"pronoun"), ""),
    ]


DECLINE = re.compile(r"decline|prefer not|don.?t wish|do not wish|not to (say|answer|disclose)|i don.?t want|do not want", re.I)
CONSENT = re.compile(r"agree|acknowledg|consent|certify|confirm|privacy|terms|accurate|true and complete", re.I)


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", (s or "").lower()).strip()


def pick_option(value: str, options: list[str]) -> Optional[int]:
    """Index of the option that best matches `value`, or None."""
    if value is None:
        return None
    v = norm(str(value))
    opts = [norm(o) for o in options]
    real = [(i, o) for i, o in enumerate(opts) if o and not re.match(r"^(select|choose|please select|--)", o)]
    if not real:
        return None
    for i, o in real:
        if o == v:
            return i
    if DECLINE.search(str(value)):
        for i, o in real:
            if DECLINE.search(o):
                return i
    if v in ("yes", "no"):
        for i, o in real:
            if o.split()[:1] == [v] or o.startswith(v + " "):
                return i
    if v == "no":
        for i, o in real:
            if re.search(r"\bnot\b|\bno\b", o) and not DECLINE.search(o):
                return i
    for i, o in real:
        if v and (v in o or o in v):
            return i
    vw = set(v.split())
    best, score = None, 0.0
    for i, o in real:
        ow = set(o.split())
        if not ow:
            continue
        s = len(vw & ow) / len(vw | ow)
        if s > score:
            best, score = i, s
    return best if score >= 0.34 else None


def rule_answer(f: Field, rules, answers: dict) -> Optional[str]:
    txt = f.text
    for pat, val in rules:
        if pat.search(f.label) or (not f.label and pat.search(txt)):
            v = val() if callable(val) else val
            if v == "__salary__":
                numeric = f.type in ("number",) or re.search(r"number|numeric|annual|\$", txt)
                v = answers.get("desired_salary") if numeric or f.options else answers.get("salary_text") or answers.get("desired_salary")
            return None if v is None else str(v)
    return None
