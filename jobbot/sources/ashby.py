from __future__ import annotations

from typing import Callable, Iterator, Optional

from ..models import Job
from ..text import html_to_text
from .base import get_json

API = "https://api.ashbyhq.com/posting-api/job-board"


def _to_job(slug: str, j: dict) -> Job:
    comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
    wt = (j.get("workplaceType") or "").lower()
    return Job(
        title=j.get("title", ""), company=slug.replace("-", " ").title(),
        url=j.get("jobUrl", ""), apply_url=j.get("applyUrl", ""),
        description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", "")),
        location=j.get("location", ""),
        remote=True if (j.get("isRemote") and wt in ("", "remote")) else (False if wt in ("onsite", "hybrid") else None),
        source="ashby", ats="ashby", posted_at=(j.get("publishedAt") or "")[:10], salary=comp,
        employment_type=j.get("employmentType", ""), external_id=f"{slug}/{j.get('id')}",
    )


def board(slug: str, title_ok: Callable[[str], bool] = lambda t: True) -> Iterator[Job]:
    data = get_json(f"{API}/{slug}", params={"includeCompensation": "true"}) or {}
    for j in data.get("jobs", []):
        if title_ok(j.get("title", "")):
            yield _to_job(slug, j)


def job(slug: str, job_id: str) -> Optional[Job]:
    for j in board(slug):
        if j.external_id.endswith(job_id):
            return j
    return None
