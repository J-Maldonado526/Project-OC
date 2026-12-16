"""Cheap, deterministic rules applied before any LLM call."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional

from .models import Job

ONSITE_HINTS = re.compile(r"\b(on-?site|in[- ]office|hybrid)\b", re.I)
REMOTE_HINTS = re.compile(r"\b(remote|work from home|wfh|telecommute|distributed)\b", re.I)


class Filter:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        c = lambda pats: [re.compile(p, re.I) for p in pats or []]
        self.title_inc = c(cfg.get("title_include"))
        self.title_exc = c(cfg.get("title_exclude"))
        self.desc_exc = c(cfg.get("description_exclude"))
        self.must = [re.compile(r"(?<![a-z0-9])" + re.escape(m.lower()) + r"(?![a-z0-9])", re.I) for m in cfg.get("must_mention_any") or []]
        rem = cfg.get("remote") or {}
        self.remote_required = rem.get("required", True)
        self.countries = {x.lower() for x in rem.get("allowed_countries") or []}
        self.max_age = cfg.get("max_age_days")

    def title_ok(self, title: str) -> bool:
        if self.title_inc and not any(p.search(title) for p in self.title_inc):
            return False
        return not any(p.search(title) for p in self.title_exc)

    def check(self, job: Job, manual: bool = False) -> Optional[str]:
        """Return a rejection reason, or None if the job passes.
        Jobs you add manually skip the title/keyword rules: you chose them."""
        text = f"{job.title}\n{job.description}".lower()
        if not manual:
            if not self.title_ok(job.title):
                return "title does not match target roles"
            if self.must and not any(m.search(text) for m in self.must):
                return "no ServiceNow / target keyword in posting"
        for p in self.desc_exc:
            if p.search(text):
                return f"excluded phrase: {p.pattern}"
        if self.remote_required and not manual:
            r = self.is_remote(job)
            if r is False:
                return "not remote"
        if self.countries and job.countries:
            if not any(c.lower() in self.countries for c in job.countries):
                return f"location restricted to {', '.join(job.countries[:3])}"
        if self.max_age and job.posted_at and not manual:
            try:
                age = (date.today() - datetime.fromisoformat(job.posted_at[:10]).date()).days
                if age > self.max_age:
                    return f"posted {age} days ago"
            except ValueError:
                pass
        return None

    @staticmethod
    def is_remote(job: Job) -> Optional[bool]:
        if job.remote is not None:
            return job.remote
        head = f"{job.title} {job.location} {job.description[:1500]}"
        if REMOTE_HINTS.search(head):
            # "Hybrid" or "onsite" mentioned in the title or location beats a passing "remote"
            if ONSITE_HINTS.search(f"{job.title} {job.location}"):
                return False
            return True
        if ONSITE_HINTS.search(head):
            return False
        return None
