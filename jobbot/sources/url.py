"""Turn a job URL (or pasted text) that YOU found into a Job.

Known ATS URLs (Greenhouse, Lever, Ashby, SmartRecruiters) go through their
public APIs. Anything else is fetched and parsed from schema.org JobPosting
JSON-LD, which most career sites (Workday, iCIMS, LinkedIn guest pages, Indeed)
embed for Google Jobs. If a site blocks the fetch, paste the description with
`jobbot add --text`.
"""
from __future__ import annotations

import json
import re
from typing import Optional

from bs4 import BeautifulSoup

from ..models import Job
from ..text import detect_ats, html_to_text
from . import ashby, greenhouse, lever, smartrecruiters
from .base import SourceError, get


def from_url(url: str) -> Job:
    url = url.strip()
    ats, slug, jid = detect_ats(url)
    job: Optional[Job] = None
    try:
        if ats == "greenhouse" and slug and jid:
            job = greenhouse.job(slug, jid)
        elif ats == "lever" and slug and jid:
            job = lever.job(slug, jid)
        elif ats == "ashby" and slug and jid:
            job = ashby.job(slug, jid)
        elif ats == "smartrecruiters" and slug and jid:
            job = smartrecruiters.job(slug, jid)
    except SourceError:
        job = None
    if job is None:
        job = _from_html(url)
    job.source = "manual"
    if not job.apply_url:
        job.apply_url = url
    if not job.ats or job.ats == "other":
        job.ats = detect_ats(job.apply_url)[0]
    return job


def from_text(text: str, title: str = "", company: str = "", url: str = "") -> Job:
    if not title:
        first = next((l.strip() for l in text.splitlines() if l.strip()), "Untitled role")
        title = first[:120]
    return Job(title=title, company=company or "Unknown", url=url or f"manual:{hash(text) & 0xffffffff:x}",
               apply_url=url, description=text.strip(), source="manual",
               ats=detect_ats(url)[0] if url else "other",
               remote=True if re.search(r"\bremote\b", text, re.I) else None)


def _from_html(url: str) -> Job:
    r = get(url, headers={"Accept": "text/html,application/xhtml+xml"})
    if r.status_code >= 400:
        raise SourceError(
            f"Could not fetch {url} (HTTP {r.status_code}). Copy the job description into a "
            f"file and run: jobbot add --text desc.txt --title '...' --company '...' --url '{url}'")
    return parse_html(r.text, r.url)


def parse_html(html: str, url: str) -> Job:
    soup = BeautifulSoup(html, "lxml")
    posting = None
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for item in _walk(data):
            if isinstance(item, dict) and item.get("@type") in ("JobPosting", ["JobPosting"]):
                posting = item
                break
        if posting:
            break
    if posting:
        org = posting.get("hiringOrganization") or {}
        loc_type = str(posting.get("jobLocationType", "")).upper()
        locs = posting.get("jobLocation") or []
        if isinstance(locs, dict):
            locs = [locs]
        loc_names = []
        for l in locs:
            a = (l or {}).get("address") or {}
            if isinstance(a, dict):
                loc_names.append(", ".join(x for x in (a.get("addressLocality"), a.get("addressRegion"), a.get("addressCountry") if isinstance(a.get("addressCountry"), str) else None) if x))
        desc = html_to_text(posting.get("description", ""))
        return Job(
            title=html_to_text(posting.get("title", "")), company=org.get("name", "") if isinstance(org, dict) else str(org),
            url=url, apply_url=url, description=desc, location="; ".join(n for n in loc_names if n),
            remote=True if "TELECOMMUTE" in loc_type or re.search(r"\bremote\b", desc[:2000], re.I) else None,
            posted_at=str(posting.get("datePosted", ""))[:10], employment_type=str(posting.get("employmentType", "")),
            ats=detect_ats(url)[0],
        )
    # Fallback: page title + main text.
    for t in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        t.decompose()
    title = (soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else
             (soup.title.get_text(strip=True) if soup.title else "Untitled role"))
    main = soup.find("main") or soup.find("article") or soup.body or soup
    text = html_to_text(str(main))
    if len(text) < 300:
        raise SourceError(f"{url} returned too little text (likely needs JavaScript or a login). "
                          "Paste the description with `jobbot add --text`.")
    og_site = soup.find("meta", property="og:site_name")
    return Job(title=title, company=og_site["content"] if og_site and og_site.get("content") else "",
               url=url, apply_url=url, description=text, ats=detect_ats(url)[0],
               remote=True if re.search(r"\bremote\b", text[:3000], re.I) else None)


def _walk(data):
    if isinstance(data, list):
        for x in data:
            yield from _walk(x)
    elif isinstance(data, dict):
        yield data
        if "@graph" in data:
            yield from _walk(data["@graph"])
