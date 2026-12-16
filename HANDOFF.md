# Handoff: continue on the user's own computer

This file briefs a Claude Code session running locally (Windows) in this
repo. Read it, then README.md, then work with the user step by step.

## Goal

Apply to as many fitting jobs as possible **on the user's behalf**: remote
ServiceNow-based Business Systems Analyst / Business Analyst / early-career
Product Owner roles. Submit applications, not just prepare them. The user
wants Claude to apply on any site: company career pages (Greenhouse, Lever,
Ashby, Jobvite, Workday, iCIMS...), links from Google, and LinkedIn posts.
Go one step at a time; the user is not a developer.

## State

- Personal files (gitignored, never commit them) were unzipped into this
  folder: `profile/master_resume.yaml` (source of truth for the resume),
  `profile/answers.yaml` (form answers), `data/jobbot.sqlite` (tracker),
  `output/applications/*` (tailored packets).
- Tailored and ready: Sedgwick #6, Bravium Mid #7, Bravium Senior #8,
  CRI Advantage #12 (`jobbot list --status tailored`).
  Bravium apply pages: https://jobs.jobvite.com/braviumconsulting/job/oNhFAfw3
  (Mid) and https://jobs.jobvite.com/braviumconsulting/job/ob7Mzfwn (Senior).
  CRI and both Bravium roles require U.S. citizenship (Bravium: Public Trust).
- 15 more `new` jobs in the tracker are unscored.

## Before the first submission, ask the user (do not guess, then save to answers.yaml)

U.S. citizenship; any felony convictions; full street address; any past
security clearance; desired salary (file has 110000, and $60/hr for contract);
years of ServiceNow experience (file: 3) and total (file: 6).

## How to apply locally

1. Setup: install Python 3.11+ (`winget install Python.Python.3.12`), then in
   this folder `py -m pip install -e .[dev]` and `py -m playwright install chromium`.
   `jobbot doctor` checks it.
2. Tailoring is done by Claude itself in-session (there is no ANTHROPIC_API_KEY):
   write the tailored JSON following `jobbot/tailor.py` (TailoredResume schema
   and RULES), run `verify()`, then `pipeline.save_packet(...)`.
3. Submitting: prefer the user's real Chrome via the Claude in Chrome
   extension (their sign-ins, passes bot checks). `jobbot apply <id>` (Playwright,
   review mode) is the fallback for Greenhouse/Lever/Ashby forms.
4. The user signs in, creates accounts/passwords and solves any CAPTCHA
   themselves; never bypass bot checks. LinkedIn: its terms forbid automated
   applying; the user accepts that risk if they choose Easy Apply. Go at a
   human pace and let them confirm.
5. After each submit: `jobbot mark <id> applied`.

## Resume rules the user set

- Never invent facts; only reword/reorder master bullets (the verify() check).
- Skills: GRC/IRM always listed first; no certifications in skills.
- Certifications appear ONLY in the Certifications section.
- Headline: mirror the target title when defensible, else
  "Senior Business Systems Analyst", followed by 2-4 specialty areas.
- Cover letters only when the posting or form requires one.
