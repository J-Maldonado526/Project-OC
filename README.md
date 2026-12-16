# jobbot: a job search system for remote ServiceNow BSA / Product Owner roles

jobbot finds relevant jobs, filters out the noise, scores how likely each one is
to get you an interview, writes a **tailored, ATS-optimized and truthful** resume
and cover letter for every good match, and fills in the application form in a
browser. You give the final OK before anything is submitted.

Mass-apply bots send the same resume everywhere. That doesn't get interviews:
recruiters search their ATS for the job's exact terms and skim the top third of
page one. jobbot rewrites the summary, skills and bullet order for each job,
using the job's own wording for skills you really have. It never adds anything
you can't back up in an interview.

```
 sources ──► rule filter ──► AI fit score ──► tailor resume + cover letter ──► fill form ──► you submit
 (APIs,       (title, remote,   (1–10, red flags,   (truth-checked, ATS          (Greenhouse, Lever,
  your links)  ServiceNow, age)  requirements)       keyword report)              Ashby, generic)
```

## Quick start

```bash
git clone https://github.com/j-maldonado526/project-oc && cd project-oc
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e .
playwright install chromium

jobbot init                         # creates profile/, .env, inbox.txt
jobbot import-resume ~/Downloads/your_resume.docx --force   # or edit profile/ by hand
ant auth login                      # or put ANTHROPIC_API_KEY=... in .env
jobbot doctor                       # checks everything
```

The `profile/` folder holds your personal data (`master_resume.yaml`,
`answers.yaml`). It is **gitignored because this repository is public**. Keep a
backup somewhere private.

## Daily routine (about 20 minutes)

```bash
jobbot run                 # pull new jobs, score them, tailor the best 20 (no applying)
open output/dashboard.html # review: fit score, ATS %, red flags, one click to each packet
jobbot apply --next 10     # opens each form already filled in; you check it and click Submit
```

After each form, type `a` (applied), `s` (skip) or `m` (do it manually later).
When you hear back: `jobbot mark 42 interview` or `jobbot mark 42 rejected`.

### Jobs you find yourself

```bash
jobbot add https://job-boards.greenhouse.io/acme/jobs/123 https://www.linkedin.com/jobs/view/4012345678
jobbot add --text jd.txt --title "ServiceNow BSA" --company "Acme" --url https://acme.wd5.myworkdayjobs.com/...
```

Or paste URLs into `inbox.txt`, one per line; the next `jobbot run` processes them.
Jobs you add yourself skip the title and keyword filters (you already chose them),
and are always tailored, whatever their fit score.

## What's in an application packet

`output/applications/0042-Acme-ServiceNow-Business-Analyst/`

| File | What it's for |
|---|---|
| `First_Last_Resume.pdf` / `.docx` | tailored resume (one column, no tables, standard headings) |
| `First_Last_Cover_Letter.pdf` / `.docx` | only when the posting asks for one (`cover_letter: auto`). If a form turns out to require one, `jobbot apply` attaches the letter drafted during tailoring. |
| `README.md` | fit score, red flags, ATS keyword match before→after, **gaps** (what the job wants that you don't show), interview talking points, full job description |
| `resume.txt` | for forms that want pasted text |
| `tailored.json` | everything the tailor wrote, including a drafted cover letter |


## How the tailoring stays truthful

`profile/master_resume.yaml` is the only source of facts. Every bullet has an id.
For each job, Claude must cite the master bullet(s) behind every line it writes.
Then a deterministic checker rejects:

- numbers that don't appear in the cited source (`5,000 users`, `30%`),
- bullets citing sources that don't exist,
- tools or modules (Flow Designer, CSM, Tableau, ...) your master resume never mentions,
- upgraded verbs: "led" or "owned" where the source says "supported",
- skills it can't trace back to your master resume.

Violations go back to Claude for one repair round. Anything left is flagged
**NEEDS REVIEW** in the packet and on the dashboard.

**The best thing you can do for results:** add more true material to
`master_resume.yaml`, especially `extra_facts` and extra bullets (modules you
touched, Flow Designer, Employee Center, team sizes, volumes). The tailor can
only use what's there, and every packet's "Gaps" section tells you which missing
keywords cost you the most.

## Sources

| Source | Key needed | Covers |
|---|---|---|
| Himalayas | no | remote jobs; the best free source for ServiceNow BA roles |
| Remotive | no | remote tech jobs |
| Company boards | no | Greenhouse / Lever / Ashby / SmartRecruiters boards in `config/companies.yaml`, plus any the bot discovers |
| **JSearch** (RapidAPI) | `RAPIDAPI_KEY` | **LinkedIn, Indeed, Glassdoor, ZipRecruiter, Dice** via Google Jobs. Highly recommended; free tier at rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch |
| Adzuna | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | big US aggregator; free at developer.adzuna.com |
| You | – | `jobbot add <url>` / `inbox.txt` / `--text` |

Edit `config/search.yaml` to change queries, title rules, excluded phrases
(clearance, etc.), max posting age, and how many jobs to score or tailor per run.
To widen beyond ServiceNow, set `must_mention_any: []`.

## Applying: what's automatic and what isn't

| Where the form is | What jobbot does |
|---|---|
| Greenhouse, Lever, Ashby, SmartRecruiters, most simple career pages | uploads resume + cover letter, fills contact, eligibility, EEO and screening questions; AI drafts open-ended answers for you to check |
| Workday, iCIMS | fills what it can, then you finish (they require an account per company) |
| LinkedIn Easy Apply, Indeed | opens the page with your packet ready. Their terms forbid bots and they ban accounts for it, so the bot never submits there. JSearch usually finds the employer's own ATS link, which the bot prefers. |

`jobbot apply --auto` submits on its own **only** when every required field was
filled from your saved answers (no AI-written free text) and there's no CAPTCHA.
Everything else falls back to "you review, you click Submit". Start in review
mode until you trust it.

Review `profile/answers.yaml` (salary, years of experience, sponsorship, EEO)
before your first application: those answers go into every form.

## Run it every morning (optional)

macOS/Linux, `crontab -e`:

```
15 7 * * 1-5 cd ~/project-oc && .venv/bin/jobbot run >> output/run.log 2>&1
```

Windows: Task Scheduler → run `C:\path\to\project-oc\.venv\Scripts\jobbot.exe run`.

## Costs

The Claude API is billed per use. Fit-scoring is a short call (low effort);
tailoring is a longer high-quality call. Roughly a few cents per scored job and
about $0.10–0.30 per tailored application with the default model (`claude-opus-5-5`).
You can set a cheaper model in `config/settings.yaml` (e.g. `claude-sonnet-5-5`).
The job sources are free, apart from optional JSearch/Adzuna paid tiers.

## Commands

```
jobbot init | doctor | import-resume FILE
jobbot run [--tailor N] [--no-ai]
jobbot search [--source himalayas company_boards ...]
jobbot score [--limit N]
jobbot tailor [ID ...] [--limit N]
jobbot add URL ... | --text FILE --title T --company C --url U
jobbot apply [ID ...] [--next N] [--auto]
jobbot list [--status tailored applied ...] | show ID | mark ID STATUS [--note ...]
jobbot dashboard
jobbot discover SLUG ...      # which ATS does a company use?
```

## Development

```bash
pip install -e ".[dev]" && pytest
```

The form-filling tests drive a real Chromium against local copies of
Greenhouse-, Lever- and Ashby-style forms. The Claude calls are stubbed in tests.
