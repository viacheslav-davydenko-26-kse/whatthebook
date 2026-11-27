"""Polite cached JSON GET for free bibliographic APIs (cache doubles as offline fixtures)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import httpx

from ..fsutil import write_text


class CachedJSON:
    def __init__(self, cache_dir: Path, min_interval: float, user_agent: str, offline: bool = False):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval = min_interval
        self.offline = offline
        self.last = 0.0
        self.disabled = False
        self.errors: list[str] = []
        self.client = httpx.Client(headers={"User-Agent": user_agent}, timeout=30, follow_redirects=True)

    def _path(self, url: str) -> Path:
        return self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".json")

    def get(self, url: str) -> dict | None:
        """Cached GET. Only real answers (200 / 404) are cached; errors are retried next run.
        A daily-quota 429 disables this client for the rest of the run (circuit breaker)."""
        p = self._path(url)
        if p.exists():
            return json.loads(p.read_text()).get("body")
        if self.offline or self.disabled:
            return None
        wait = self.last + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        for attempt in range(3):
            try:
                r = self.client.get(url)
                self.last = time.monotonic()
                if r.status_code == 404:
                    write_text(p, json.dumps({"url": url, "body": None}))
                    return None
                if r.status_code == 429 and "per day" in r.text.lower():
                    self.disabled = True
                    self.errors.append(f"daily quota exhausted: {url.split('?')[0]}")
                    return None
                if r.status_code in (429, 500, 502, 503):
                    time.sleep(5 * (attempt + 1))
                    continue
                r.raise_for_status()
                body = r.json()
                write_text(p, json.dumps({"url": url, "body": body}, ensure_ascii=False))
                return body
            except (httpx.HTTPError, ValueError) as e:
                self.errors.append(repr(e)[:200])
                time.sleep(3 * (attempt + 1))
        return None
