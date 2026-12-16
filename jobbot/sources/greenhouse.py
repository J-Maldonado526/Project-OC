from __future__ import annotations

from typing import Callable, Iterator, Optional

from ..models import Job
from ..text import html_to_text
from .base import get_json

API = "https://boards-api.greenhouse.io/v1/boards"


def _remote(loc: str, text: str) -> Optional[bool]:
    s = (loc + " " + text[:3000]).lower()
    if "remote" in s or "work from home" in s:
        return True
    return None


def _to_job(slug: str, j: dict) -> Job:
    loc = (j.get("location") or {}).get("name", "")
    desc = html_to_text(j.get("content", ""))
    return Job(
        title=j.get("title", ""), company=j.get("company_name") or slug.title(),
        url=j.get("absolute_url", ""), apply_url=j.get("absolute_url", ""),
        description=desc, location=loc, remote=_remote(loc, desc), source="greenhouse",
        ats="greenhouse", posted_at=(j.get("first_published") or j.get("updated_at") or "")[:10],
        external_id=f"{slug}/{j.get('id')}",
    )


def board(slug: str, title_ok: Callable[[str], bool] = lambda t: True) -> Iterator[Job]:
    data = get_json(f"{API}/{slug}/jobs", params={"content": "true"}) or {}
    for j in data.get("jobs", []):
        if title_ok(j.get("title", "")):
            yield _to_job(slug, j)


def job(slug: str, job_id: str) -> Optional[Job]:
    j = get_json(f"{API}/{slug}/jobs/{job_id}")
    return _to_job(slug, j) if j else None


def questions(slug: str, job_id: str) -> list[dict]:
    j = get_json(f"{API}/{slug}/jobs/{job_id}", params={"questions": "true"}) or {}
    return j.get("questions", []) + j.get("location_questions", [])
