from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Iterator, Optional

from ..models import Job
from ..text import html_to_text
from .base import get_json

API = "https://api.lever.co/v0/postings"


def _to_job(slug: str, j: dict) -> Job:
    cats = j.get("categories") or {}
    parts = [j.get("descriptionPlain") or html_to_text(j.get("description", ""))]
    for lst in j.get("lists") or []:
        parts.append(f"\n{lst.get('text','')}\n{html_to_text(lst.get('content',''))}")
    parts.append(j.get("additionalPlain") or "")
    loc = cats.get("location", "")
    wt = (j.get("workplaceType") or "").lower()
    posted = ""
    if j.get("createdAt"):
        posted = datetime.fromtimestamp(j["createdAt"] / 1000, tz=timezone.utc).date().isoformat()
    return Job(
        title=j.get("text", ""), company=slug.replace("-", " ").title(),
        url=j.get("hostedUrl", ""), apply_url=j.get("applyUrl", ""),
        description="\n".join(p for p in parts if p).strip(), location=loc,
        remote=True if wt == "remote" or "remote" in loc.lower() else (False if wt in ("onsite", "on-site") else None),
        source="lever", ats="lever", posted_at=posted,
        employment_type=cats.get("commitment", ""), countries=[j["country"]] if j.get("country") else [],
        external_id=f"{slug}/{j.get('id')}",
    )


def board(slug: str, title_ok: Callable[[str], bool] = lambda t: True) -> Iterator[Job]:
    data = get_json(f"{API}/{slug}", params={"mode": "json"})
    if not isinstance(data, list):
        return
    for j in data:
        if title_ok(j.get("text", "")):
            yield _to_job(slug, j)


def job(slug: str, job_id: str) -> Optional[Job]:
    j = get_json(f"{API}/{slug}/{job_id}", params={"mode": "json"})
    return _to_job(slug, j) if isinstance(j, dict) and j.get("id") else None
