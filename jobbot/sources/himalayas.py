"""Himalayas.app: free remote-jobs API, strong coverage of ServiceNow BA roles."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterator

from ..models import Job
from ..text import html_to_text
from .base import get_json

API = "https://himalayas.app/jobs/api/search"


def _to_job(j: dict) -> Job:
    salary = ""
    if j.get("minSalary") or j.get("maxSalary"):
        salary = f"{j.get('currency') or ''} {j.get('minSalary') or '?'}-{j.get('maxSalary') or '?'} {j.get('salaryPeriod') or ''}".strip()
    posted = ""
    if j.get("pubDate"):
        posted = datetime.fromtimestamp(int(j["pubDate"]), tz=timezone.utc).date().isoformat()
    countries = j.get("locationRestrictions") or []
    return Job(
        title=j.get("title", "").strip(),
        company=j.get("companyName", "").strip(),
        url=j.get("guid") or j.get("applicationLink", ""),
        apply_url=j.get("applicationLink", ""),
        description=html_to_text(j.get("description", "")),
        location=", ".join(countries[:5]) if len(countries) <= 5 else f"{len(countries)} countries",
        countries=countries,
        remote=True,
        source="himalayas",
        ats="himalayas",
        posted_at=posted,
        salary=salary,
        employment_type=j.get("employmentType") or "",
        seniority=", ".join(j.get("seniority") or []),
    )


def search(queries: list[str], cfg: dict, pages: int = 3) -> Iterator[Job]:
    for q in queries:
        for page in range(1, pages + 1):
            data = get_json(API, params={"q": q, "country": "US", "page": page})
            jobs = (data or {}).get("jobs") or []
            for j in jobs:
                yield _to_job(j)
            if len(jobs) < 20:
                break
