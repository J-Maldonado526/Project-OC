"""Adzuna: large US aggregator. Free key at https://developer.adzuna.com/
Descriptions from the API are truncated; the full text is fetched when you
tailor (from the posting page)."""
from __future__ import annotations

import os
from typing import Iterator

from ..models import Job
from ..text import html_to_text
from .base import get_json


def search(queries: list[str], cfg: dict) -> Iterator[Job]:
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        return
    days = cfg.get("max_age_days", 30)
    for q in queries:
        data = get_json(
            "https://api.adzuna.com/v1/api/jobs/us/search/1",
            params={"app_id": app_id, "app_key": app_key, "what": q, "what_or": "remote",
                    "results_per_page": 50, "max_days_old": days, "content-type": "application/json"},
        ) or {}
        for j in data.get("results", []):
            desc = html_to_text(j.get("description", ""))
            yield Job(
                title=html_to_text(j.get("title", "")), company=(j.get("company") or {}).get("display_name", ""),
                url=j.get("redirect_url", ""), apply_url=j.get("redirect_url", ""),
                description=desc, location=(j.get("location") or {}).get("display_name", ""),
                remote=("remote" in (desc + j.get("title", "")).lower()) or None,
                source="adzuna", ats="other", posted_at=(j.get("created") or "")[:10],
                salary=f"{j.get('salary_min','')}-{j.get('salary_max','')}" if j.get("salary_min") else "",
                employment_type=j.get("contract_type") or "", countries=["United States"],
            )
