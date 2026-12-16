from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class Job:
    title: str
    company: str
    url: str                       # canonical posting URL
    description: str = ""          # plain text
    location: str = ""
    remote: Optional[bool] = None
    source: str = ""               # himalayas, greenhouse, manual, ...
    apply_url: str = ""            # where the application form lives
    ats: str = ""                  # greenhouse | lever | ashby | smartrecruiters | workday | other
    posted_at: str = ""            # ISO date if known
    salary: str = ""
    employment_type: str = ""
    seniority: str = ""
    countries: list[str] = field(default_factory=list)
    external_id: str = ""

    @property
    def key(self) -> str:
        """Stable de-dupe key: same company + normalized title = same job
        (the same role is often cross-posted on several boards)."""
        norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
        company = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|company)\b", "", norm(self.company)).strip()
        title = norm(re.sub(r"\(.*?\)", "", self.title))
        return hashlib.sha1(f"{company}|{title}".encode()).hexdigest()[:16]

    def to_dict(self) -> dict:
        return asdict(self)
