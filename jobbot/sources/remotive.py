from __future__ import annotations

from typing import Iterator

from ..models import Job
from ..text import html_to_text
from .base import get_json

API = "https://remotive.com/api/remote-jobs"


def search(queries: list[str], cfg: dict) -> Iterator[Job]:
    for q in queries:
        data = get_json(API, params={"search": q, "limit": 100}) or {}
        for j in data.get("jobs", []):
            loc = j.get("candidate_required_location") or ""
            yield Job(
                title=j.get("title", ""), company=j.get("company_name", ""),
                url=j.get("url", ""), apply_url=j.get("url", ""),
                description=html_to_text(j.get("description", "")),
                location=loc, countries=[c.strip() for c in loc.split(",") if c.strip()],
                remote=True, source="remotive", ats="remotive",
                posted_at=(j.get("publication_date") or "")[:10],
                salary=j.get("salary") or "", employment_type=j.get("job_type") or "",
            )
