"""One visible Chromium session (SeleniumBase UC/CDP mode) with per-domain pacing
and a human-in-the-loop pause on captcha / block pages. No automated solving."""

from __future__ import annotations

import contextlib
import random
import sys
import time
from collections.abc import Callable, Iterator

from seleniumbase import SB

from .config import Config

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
)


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

    @property
    def cdp(self):
        return self.sb.cdp

    def text(self) -> str:
        return self.cdp.evaluate("document.body ? document.body.innerText : ''") or ""

    def is_blocked(self) -> bool:
        url = (self.cdp.get_current_url() or "").lower()
        if any(m in url for m in BLOCK_URL_MARKERS):
            return True
        body = self.text().lower()[:5000]
        if any(m in body for m in BLOCK_TEXT_MARKERS):
            return True
        has_recaptcha = self.cdp.evaluate(
            "!!document.querySelector('iframe[src*=\"recaptcha\"], iframe[src*=\"challenges.cloudflare\"]')"
        )
        return bool(has_recaptcha)

    def wait_for_human_if_blocked(self, check: Callable[[], bool] | None = None) -> bool:
        """If a block page is showing, alert and poll until it clears. Returns False on timeout."""
        check = check or self.is_blocked
        if not check():
            return True
        self.captchas += 1
        limit = float(self.cfg.section("browser").get("captcha_wait", 600))
        sys.stdout.write("\a")
        print(f"\n*** CAPTCHA / block page detected. Please solve it in the browser window "
              f"(waiting up to {int(limit)} s) ***", flush=True)
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            time.sleep(3)
            try:
                if not check():
                    print("*** Cleared, continuing. ***", flush=True)
                    time.sleep(2)
                    return True
            except Exception:
                continue
        print("*** Not cleared in time; marking item blocked. ***", flush=True)
        return False


@contextlib.contextmanager
def open_browser(cfg: Config) -> Iterator[Browser]:
    bcfg = cfg.section("browser")
    w, h = bcfg.get("window", [1440, 1000])
    cfg.browser_profile.mkdir(parents=True, exist_ok=True)
    with SB(uc=True, headed=True, binary_location=bcfg.get("binary"),
            user_data_dir=str(cfg.browser_profile), window_size=f"{w},{h}") as sb:
        sb.activate_cdp_mode("about:blank")
        yield Browser(sb, cfg)
