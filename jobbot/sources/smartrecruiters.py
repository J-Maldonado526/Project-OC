from __future__ import annotations

from typing import Callable, Iterator, Optional

from ..models import Job
from ..text import html_to_text
from .base import get_json

API = "https://api.smartrecruiters.com/v1/companies"


def _detail(company: str, pid: str) -> Optional[Job]:
    d = get_json(f"{API}/{company}/postings/{pid}")
    if not d:
        return None
    secs = ((d.get("jobAd") or {}).get("sections") or {})
    desc = "\n\n".join(
        f"{(s or {}).get('title','')}\n{html_to_text((s or {}).get('text',''))}"
        for s in (secs.get("jobDescription"), secs.get("qualifications"), secs.get("additionalInformation"),
                  secs.get("companyDescription")) if s
    )
    loc = d.get("location") or {}
    return Job(
        title=d.get("name", ""), company=(d.get("company") or {}).get("name", company),
        url=d.get("postingUrl") or f"https://jobs.smartrecruiters.com/{company}/{pid}",
        apply_url=d.get("applyUrl") or d.get("postingUrl", ""),
        description=desc, location=loc.get("fullLocation", ""),
        remote=bool(loc.get("remote")) or None, source="smartrecruiters", ats="smartrecruiters",
        posted_at=(d.get("releasedDate") or "")[:10],
        countries=["United States"] if (loc.get("country") or "").lower() == "us" else [loc.get("country", "")],
        external_id=f"{company}/{pid}",
    )


def board(company: str, title_ok: Callable[[str], bool] = lambda t: True) -> Iterator[Job]:
    offset = 0
    while True:
        data = get_json(f"{API}/{company}/postings", params={"limit": 100, "offset": offset}) or {}
        content = data.get("content", [])
        for p in content:
            if title_ok(p.get("name", "")):
                j = _detail(company, p["id"])
                if j:
                    yield j
        offset += len(content)
        if not content or offset >= data.get("totalFound", 0):
            break


def job(company: str, pid: str) -> Optional[Job]:
    return _detail(company, pid)
