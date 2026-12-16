from __future__ import annotations

from typing import Iterator

from ..models import Job
from ..text import html_to_text
from .base import get_json

API = "https://remoteok.com/api"


def search(queries: list[str], cfg: dict) -> Iterator[Job]:
    # Remote OK has no free-text search; pull relevant tags. Their API terms ask
    # that you credit Remote OK as the source, which the `source` field does.
    seen = set()
    for tag in ("servicenow", "business-analyst", "product-owner"):
        data = get_json(API, params={"tag": tag}) or []
        for j in data[1:]:  # first element is a legal notice
            if j.get("id") in seen:
                continue
            seen.add(j.get("id"))
            yield Job(
                title=j.get("position", ""), company=j.get("company", ""),
                url=j.get("url", ""), apply_url=j.get("apply_url") or j.get("url", ""),
                description=html_to_text(j.get("description", "")),
                location=j.get("location") or "", remote=True, source="remoteok", ats="remoteok",
                posted_at=(j.get("date") or "")[:10],
            )
