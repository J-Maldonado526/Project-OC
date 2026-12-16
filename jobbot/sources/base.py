from __future__ import annotations

import time
from typing import Any

import requests

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"

_session = requests.Session()
_session.headers.update({"User-Agent": UA, "Accept": "application/json, text/html;q=0.9, */*;q=0.8"})


class SourceError(Exception):
    pass


def get(url: str, params: dict | None = None, headers: dict | None = None,
        timeout: int = 25, retries: int = 2) -> requests.Response:
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = _session.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code in (429, 502, 503, 504) and attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            return r
        except requests.RequestException as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise SourceError(f"GET {url} failed: {last}")


def get_json(url: str, **kw) -> Any:
    r = get(url, **kw)
    if r.status_code == 404:
        return None
    if r.status_code >= 400:
        raise SourceError(f"GET {r.url} -> HTTP {r.status_code}")
    return r.json()
