from __future__ import annotations

import html as _html
import re
from typing import Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup


def html_to_text(s: str) -> str:
    if not s:
        return ""
    if "<" not in s and "&" in s:
        s = _html.unescape(s)
    if "&lt;" in s:          # Greenhouse double-escapes its HTML
        s = _html.unescape(s)
    soup = BeautifulSoup(s, "lxml")
    for br in soup.find_all(["br"]):
        br.replace_with("\n")
    for li in soup.find_all("li"):
        li.insert_before("\n• ")
    for blk in soup.find_all(["p", "div", "h1", "h2", "h3", "h4", "ul", "ol", "tr"]):
        blk.insert_after("\n")
    text = soup.get_text()
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


ATS_PATTERNS = [
    ("greenhouse", re.compile(r"(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_app\?for=)?([^/?#&]+)(?:/jobs/(\d+))?")),
    ("lever", re.compile(r"jobs\.(?:eu\.)?lever\.co/([^/?#]+)(?:/([0-9a-f-]{36}))?")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([^/?#]+)(?:/([0-9a-f-]{36}))?")),
    ("smartrecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([^/?#]+)(?:/(\d+))?")),
    ("workable", re.compile(r"apply\.workable\.com/([^/?#]+)(?:/j/([A-Z0-9]+))?")),
    ("workday", re.compile(r"([a-z0-9-]+)\.(?:wd\d+\.)?myworkdayjobs\.com")),
    ("icims", re.compile(r"([a-z0-9-]+)\.icims\.com")),
    ("bamboohr", re.compile(r"([a-z0-9-]+)\.bamboohr\.com")),
    ("jobvite", re.compile(r"jobs\.jobvite\.com/([^/?#]+)")),
    ("linkedin", re.compile(r"linkedin\.com/jobs")),
    ("indeed", re.compile(r"indeed\.com")),
    ("dice", re.compile(r"dice\.com")),
]


def detect_ats(url: str) -> tuple[str, Optional[str], Optional[str]]:
    """Return (ats, company_slug, job_id) for a URL; ats='other' if unknown."""
    if not url:
        return "other", None, None
    for name, pat in ATS_PATTERNS:
        m = pat.search(url)
        if m:
            groups = m.groups()
            slug = groups[0] if groups else None
            jid = groups[1] if len(groups) > 1 else None
            return name, slug, jid
    # Greenhouse-hosted jobs on a company's own site
    m = re.search(r"[?&]gh_jid=(\d+)", url)
    if m:
        return "greenhouse", None, m.group(1)
    return "other", None, None


def domain(url: str) -> str:
    try:
        return urlparse(url).netloc.lower()
    except ValueError:
        return ""


def slugify(s: str, n: int = 60) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-")[:n] or "job"
