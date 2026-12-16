"""Job sources. Each search source yields `Job` objects."""
from __future__ import annotations

import logging
from typing import Callable, Iterable, Iterator

from ..models import Job
from . import adzuna, ashby, greenhouse, himalayas, jsearch, lever, remoteok, remotive, smartrecruiters
from .base import SourceError

log = logging.getLogger("jobbot")

SEARCH_SOURCES = {
    "himalayas": himalayas.search,
    "remotive": remotive.search,
    "remoteok": remoteok.search,
    "adzuna": adzuna.search,
    "jsearch": jsearch.search,
}

BOARD_SOURCES = {
    "greenhouse": greenhouse.board,
    "lever": lever.board,
    "ashby": ashby.board,
    "smartrecruiters": smartrecruiters.board,
}


def run_all(cfg: dict, companies: dict, title_ok: Callable[[str], bool],
            only: Iterable[str] | None = None) -> Iterator[tuple[str, Job]]:
    enabled = cfg.get("sources", {})
    only = set(only or [])
    queries = cfg.get("queries", [])
    for name, fn in SEARCH_SOURCES.items():
        if (only and name not in only) or (not only and not enabled.get(name, False)):
            continue
        try:
            for job in fn(queries, cfg):
                yield name, job
        except SourceError as e:
            log.warning("source %s failed: %s", name, e)
    if (only and "company_boards" not in only) or (not only and not enabled.get("company_boards", True)):
        return
    for ats, slugs in companies.items():
        fn = BOARD_SOURCES.get(ats)
        if not fn:
            continue
        for slug in slugs:
            try:
                for job in fn(slug, title_ok=title_ok):
                    yield f"{ats}:{slug}", job
            except SourceError as e:
                log.warning("board %s/%s failed: %s", ats, slug, e)
