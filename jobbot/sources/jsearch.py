"""JSearch (RapidAPI): pulls Google-for-Jobs results, i.e. LinkedIn, Indeed,
Glassdoor, ZipRecruiter, Dice and company sites. Free tier ~200 req/month at
https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch . We prefer the
employer's direct apply link so the bot can use the company's own ATS form."""
from __future__ import annotations

import os
from typing import Iterator

from ..models import Job
from ..text import detect_ats
from .base import get_json

HOST = "jsearch.p.rapidapi.com"
PREFERRED = ("greenhouse", "lever", "ashby", "smartrecruiters", "workable", "workday", "icims")


def _best_apply(j: dict) -> str:
    opts = j.get("apply_options") or []
    for o in opts:  # an ATS we can fill automatically
        if detect_ats(o.get("apply_link", ""))[0] in PREFERRED:
            return o["apply_link"]
    for o in opts:
        if o.get("is_direct"):
            return o.get("apply_link", "")
    return j.get("job_apply_link", "")


def search(queries: list[str], cfg: dict) -> Iterator[Job]:
    key = os.environ.get("RAPIDAPI_KEY")
    if not key:
        return
    headers = {"X-RapidAPI-Key": key, "X-RapidAPI-Host": HOST}
    for q in queries[:8]:   # conserve the free quota
        data = get_json(f"https://{HOST}/search", headers=headers, params={
            "query": f"{q} remote", "page": 1, "num_pages": 1, "country": "us",
            "date_posted": "month", "remote_jobs_only": "true",
        }) or {}
        for j in data.get("data", []) or []:
            apply = _best_apply(j)
            ats = detect_ats(apply)[0]
            loc = ", ".join(x for x in (j.get("job_city"), j.get("job_state"), j.get("job_country")) if x)
            sal = ""
            if j.get("job_min_salary"):
                sal = f"{j.get('job_min_salary')}-{j.get('job_max_salary')} {j.get('job_salary_period') or ''}".strip()
            yield Job(
                title=j.get("job_title", ""), company=j.get("employer_name", ""),
                url=apply or j.get("job_google_link", ""), apply_url=apply,
                description=j.get("job_description", ""), location=loc or "Remote",
                remote=bool(j.get("job_is_remote")), source=f"jsearch/{j.get('job_publisher','')}",
                ats=ats, posted_at=(j.get("job_posted_at_datetime_utc") or "")[:10], salary=sal,
                employment_type=j.get("job_employment_type") or "", countries=["United States"],
                external_id=j.get("job_id", ""),
            )
