"""One visible Chromium session (SeleniumBase UC/CDP mode) with per-domain pacing
and a human-in-the-loop pause on captcha / block pages. No automated solving."""

from __future__ import annotations

import contextlib
import json
import random
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import urlparse

from seleniumbase import SB

from .config import Config
from .notify import alarm, notify

# Signatures of block / captcha pages, checked against URL and visible text.
BLOCK_URL_MARKERS = ("/sorry/", "captcha", "/challenge")
BLOCK_TEXT_MARKERS = (
    "unusual traffic from your computer",
    "our systems have detected unusual traffic",
    "enter the characters you see below",
    "verify you are human",
    "are you a robot",
    "pardon our interruption",
    "access denied",
    "checking your browser",
    "verifying your request",  # Google interstitial ("You'll be able to continue in a few seconds"); seen in M3
)


class PageLoadError(RuntimeError):
    pass


class Pacer:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.last: dict[str, float] = {}

    def wait(self, domain: str) -> float:
        min_s, jitter = self.cfg.pacing(domain)
        due = self.last.get(domain, 0.0) + min_s + random.uniform(0, jitter)
        delay = max(0.0, due - time.monotonic())
        if delay:
            time.sleep(delay)
        self.last[domain] = time.monotonic()
        return delay


class Browser:
    def __init__(self, sb, cfg: Config):
        self.sb = sb
        self.cfg = cfg
        self.pacer = Pacer(cfg)
        self.captchas = 0
        self.missed = 0  # captchas in a row that nobody solved; reset by a solve or a finished item

    @property
    def cdp(self):
        return self.sb.cdp

    @property
    def give_up(self) -> bool:
        """True once `captcha_max_missed` captchas in a row went unsolved (0: never): nobody is there,
        so the run should stop instead of sending more requests to a site that is blocking."""
        most = int(self.cfg.section("browser").get("captcha_max_missed", 2))
        return most > 0 and self.missed >= most

    def stop_message(self) -> str:
        msg = (f"Stopped after {self.missed} missed captchas in a row. Nothing finished is lost: "
               "wait a few hours, then rerun the same command.")
        notify("WhatTheBook: run stopped", msg, "wtb-captcha-stop")
        return f"*** {msg} ***"

    def js(self, code: str):
        """Evaluate JavaScript. SeleniumBase's cdp.evaluate rewrites a last line starting with
        'return ' (it strips the word), which breaks multi-line IIFEs; a trailing ';' line avoids it."""
        return self.cdp.evaluate(code.strip() + "\n;")

    def page_error(self) -> str:
        """Chromium's own error page (no network, DNS, connection reset): returns e.g. 'ERR_INTERNET_DISCONNECTED'."""
        url = self.cdp.get_current_url() or ""
        html = self.js("(() => (document.documentElement && document.documentElement.innerHTML || '').slice(0, 400000))()") or ""
        if url.startswith("chrome-error://") or ("neterror" in html and "ERR_" in html):
            import re
            m = re.search(r"(?:net::)?(ERR_[A-Z_]+)", html)
            return m.group(1) if m else "ERR_UNKNOWN"
        return ""

    def open(self, url: str, settle: float = 0.0, retries: int = 2) -> None:
        """Navigate; on a Chromium error page wait and retry, then raise PageLoadError.
        A failed load must never be mistaken for 'no offers'."""
        for attempt in range(retries + 1):
            self.cdp.open(url)
            if settle:
                time.sleep(settle)
            err = self.page_error()
            if not err:
                return
            print(f"*** page load failed ({err}) for {url[:80]}; retry {attempt + 1}/{retries} ***", flush=True)
            time.sleep(20 * (attempt + 1))
        raise PageLoadError(f"{err} {url}")

    def settle(self, selector: str = "", timeout: float = 8.0, extra: float = 0.8) -> bool:
        """Wait until the page has loaded and (if given) `selector` matches, polling every 0.4 s, then a
        short extra pause for late scripts. Returns False on timeout (e.g. a page with no results).
        Replaces the fixed 5-7 s sleeps of M2 (M4 speed-up)."""
        js = "(() => document.readyState === 'complete' && %s)()" % (
            "!!document.querySelector(%s)" % json.dumps(selector) if selector else "true")
        deadline = time.monotonic() + timeout
        ok = False
        while time.monotonic() < deadline:
            try:
                if self.js(js):
                    ok = True
                    break
            except Exception:  # noqa: BLE001 - page mid-navigation
                pass
            time.sleep(0.4)
        time.sleep(extra)
        return ok

    def text(self) -> str:
        return self.cdp.evaluate("document.body ? document.body.innerText : ''") or ""

    def is_blocked(self) -> bool:
        url = (self.cdp.get_current_url() or "").lower()
        if any(m in url for m in BLOCK_URL_MARKERS):
            return True
        body = self.text().lower()[:5000]
        if any(m in body for m in BLOCK_TEXT_MARKERS):
            return True
        # only a *visible*, sizeable challenge counts (sites embed invisible reCAPTCHA iframes routinely)
        has_challenge = self.cdp.evaluate(
            "(() => { for (const f of document.querySelectorAll('iframe[src*=\"recaptcha\"], "
            "iframe[src*=\"challenges.cloudflare\"], iframe[src*=\"hcaptcha\"]')) { const r = f.getBoundingClientRect();"
            " if (r.width > 200 && r.height > 60 && getComputedStyle(f).visibility !== 'hidden') return true; }"
            " return false; })()"
        )
        return bool(has_challenge)

    def wait_for_human_if_blocked(self, check: Callable[[], bool] | None = None) -> bool:
        """If a block page is showing, alert and poll until it clears. Returns False on timeout."""
        check = check or self.is_blocked
        if not check():
            return True
        self.captchas += 1
        bcfg = self.cfg.section("browser")
        limit = float(bcfg.get("captcha_wait", 600))
        every = float(bcfg.get("captcha_remind", 60))  # 0: notify once
        site = urlparse(self.cdp.get_current_url() or "").hostname or "unknown site"
        tag = f"wtb-captcha-{site}"
        body = f"Solve it in the browser window on {site}."
        if self.missed:
            body += f" Missed in a row before this one: {self.missed}."
        print(f"\n*** CAPTCHA / block page detected. {body} (waiting up to {int(limit)} s) ***", flush=True)
        deadline = time.monotonic() + limit
        remind_at = time.monotonic()
        while time.monotonic() < deadline:
            if remind_at is not None and time.monotonic() >= remind_at:
                left = max(1, round((deadline - time.monotonic()) / 60))
                notify("WhatTheBook: captcha", f"{body} About {left} min left.", tag)
                alarm()
                remind_at = time.monotonic() + every if every > 0 else None
            time.sleep(3)
            try:
                if not check():
                    self.missed = 0
                    print("*** Cleared, continuing. ***", flush=True)
                    notify("WhatTheBook: captcha cleared", f"{site}: continuing.", tag, urgent=False)
                    time.sleep(2)
                    return True
            except Exception:
                continue
        self.missed += 1
        print(f"*** Not cleared in time; marking item blocked. Missed in a row: {self.missed} ***", flush=True)
        notify("WhatTheBook: captcha missed",
               f"{site}: item marked blocked. Missed in a row: {self.missed}. A rerun retries it.", tag)
        return False


@contextlib.contextmanager
def open_browser(cfg: Config, profile: "Path | None" = None) -> Iterator[Browser]:
    """`profile` overrides the profile directory (parallel offer workers use one copy per site)."""
    bcfg = cfg.section("browser")
    w, h = bcfg.get("window", [1440, 1000])
    profile = profile or cfg.browser_profile
    profile.mkdir(parents=True, exist_ok=True)
    with SB(uc=True, headed=True, binary_location=bcfg.get("binary"),
            user_data_dir=str(profile), window_size=f"{w},{h}") as sb:
        sb.activate_cdp_mode("about:blank")
        yield Browser(sb, cfg)
