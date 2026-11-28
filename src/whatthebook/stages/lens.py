"""Stage 1: Google Lens (search by image) in the visible browser.

Captures the AI Overview text, the result matches (source + title) on the "All" tab and
optionally the "Exact matches" tab, plus real bookseller URLs/ISBNs embedded in the page.
Raw HTML and innerText are saved for offline replay and fixtures."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from ..browser import Browser
from ..config import Config
from ..models import LensMatch, LensResult, Photo
from ..store import Store
from ..textutil import isbns_in_url

STAGE, VERSION = "lens", 1
DOMAIN = "google.com"
START_URL = "https://www.google.com/imghp?hl=en"

JS_GOTO_LINKS = """(() => { const r=[]; for (const a of document.querySelectorAll('a[href*="/goto?url="], a[href^="http"]')) {
  const t=(a.innerText||'').trim(); if(!t) continue; r.push(t.slice(0,300)); } return JSON.stringify(r); })()"""

BOOK_DOMAINS = (
    "amazon.", "abebooks.", "ebay.", "thriftbooks.", "worldofbooks.", "wob.com", "biblio.com",
    "bookfinder.", "goodreads.", "openlibrary.org", "books.google.", "bookshop.org", "alibris.",
    "booklooker.", "zvab.", "eurobuch.", "printrecarti.", "anticariat", "okazii.", "allegro.",
    "antykwariat", "betterworldbooks.", "barnesandnoble.", "waterstones.", "thenile.",
)
URL_RE = re.compile(r'https?://[^\s"\'<>\\]+')
AI_END_MARKERS = ("AI can make mistakes", "Would you like", "Are you looking for", "Do you want")
UI_LINES = {"Skip to main content", "Accessibility help", "Select text", "Translate", "Sign in",
            "AI Mode", "All", "Exact matches", "Visual matches", "Feedback", "Search Results",
            "Report inappropriate predictions", "AI Overview", "Show more", "Show all"}


def extract_ai_overview(text: str) -> str:
    if "AI Overview" not in text:
        return ""
    body = text.split("AI Overview", 1)[1]
    for m in AI_END_MARKERS:
        if m in body:
            body = body.split(m, 1)[0]
    return body.strip()


def parse_match_lines(lines: list[str], tab: str) -> list[LensMatch]:
    """Each Lens result anchor's innerText is 'Source\\nTitle[\\nextra]' (All tab) or
    'Title\\n<dims>\\nSource' (Exact tab)."""
    out: list[LensMatch] = []
    seen = set()
    dims = re.compile(r"^\d+x\d[\d\s ]*$")
    for raw in lines:
        parts = [p.strip() for p in raw.split("\n") if p.strip()]
        parts = [p for p in parts if p not in UI_LINES]
        if len(parts) < 2:
            continue
        if tab == "exact":
            dim_idx = next((i for i, p in enumerate(parts) if dims.match(p)), None)
            if dim_idx is None or dim_idx + 1 >= len(parts):
                continue
            title, source = parts[0], parts[dim_idx + 1]
            extra = " ".join(p for p in parts[1:dim_idx] if p != "·")
        else:
            source, title = parts[0], parts[1]
            extra = " ".join(parts[2:])
        if len(title) < 3 or title.startswith("http"):
            continue
        key = (source.lower(), title.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(LensMatch(source=source, title=title, tab=tab, extra=extra))
    return out


def extract_urls(html: str) -> list[str]:
    urls = []
    for u in URL_RE.findall(html.replace("\\u003d", "=").replace("\\u0026", "&").replace("&amp;", "&")):
        u = u.split("&quot;")[0].rstrip(".,);]")
        if any(d in u for d in BOOK_DOMAINS) and "google." not in u and u not in urls:
            urls.append(u)
    return urls


def _wait_results(br: Browser, timeout: float = 30) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        t = br.text()
        if "Visual matches" in t and ("AI Overview" in t or "Search Results" in t) and len(t) > 600:
            time.sleep(2)  # let the AI overview finish streaming
            return True
        if br.is_blocked():
            return False
        time.sleep(1)
    return False


def stage_name(variant: str = "") -> str:
    return f"{STAGE}-{variant}" if variant else STAGE


def _prefix(photo_id: str, variant: str = "") -> str:
    return f"{photo_id}_{variant}" if variant else photo_id


def run_lens(photo: Photo, br: Browser, cfg: Config, store: Store, redo: bool = False,
             variant: str = "", query_text: str = "") -> LensResult:
    """Search by image; with `query_text`, also type it into "Add to your search" (multisearch)."""
    stage = stage_name(variant)
    if not redo:
        cached = store.get(photo.id, stage, VERSION, LensResult)
        if cached and not is_empty(cached):  # an empty "ok" (cached before the M3 fix) is retried
            return cached
    raw_dir = cfg.work_dir / "raw" / "lens"
    raw_dir.mkdir(parents=True, exist_ok=True)
    tabs = [] if query_text else cfg.section("identify").get("lens_tabs", ["Exact matches"])
    pre = _prefix(photo.id, variant)
    res = LensResult(photo_id=photo.id)
    t0 = time.monotonic()
    captchas_before = br.captchas
    try:
        br.pacer.wait(DOMAIN)
        br.cdp.open(START_URL)
        time.sleep(2.5)
        if not br.wait_for_human_if_blocked():
            res.status = "blocked"
            return _finish(res, t0, br, captchas_before, store, photo, stage)
        br.cdp.click('[aria-label="Search by image"]')
        time.sleep(1.5)
        br.cdp.select('input[type="file"]', timeout=10).send_file(str(Path(photo.norm_path).resolve()))
        if not _wait_results(br):
            if not br.wait_for_human_if_blocked() or not _wait_results(br, 20):
                res.status = "blocked" if br.is_blocked() else "failed"
                res.error = "results did not load"
                return _finish(res, t0, br, captchas_before, store, photo, stage)
        if query_text:
            box = 'textarea[placeholder="Add to your search"]'
            for attempt in (1, 2):
                br.pacer.wait(DOMAIN)
                br.cdp.click(box)
                time.sleep(1)
                br.cdp.type(box, query_text + "\n")
                time.sleep(6)
                if not br.wait_for_human_if_blocked():
                    res.status = "blocked"
                    return _finish(res, t0, br, captchas_before, store, photo, stage)
                if _query_applied(br, query_text):
                    break
                # A human cleared "Verifying your request" by going back to the image-only page: the query is
                # gone. Type it again once; never save image-only results as the query's (owner 2026-11-28).
                if attempt == 2:
                    res.status = "blocked"
                    res.error = "query not applied after the block was cleared"
                    return _finish(res, t0, br, captchas_before, store, photo, stage)
                print("*** Block cleared, but the page has no text query (back to the image-only results); "
                      "typing the query again. ***", flush=True)
            _wait_stable(br)
        all_text = br.text()
        all_html = br.cdp.get_page_source()
        all_links = json.loads(br.cdp.evaluate(JS_GOTO_LINKS))
        shot = raw_dir / f"{pre}_all.png"
        br.cdp.save_screenshot(str(shot))
        res.screenshot_path = str(shot)
        res.ai_overview = extract_ai_overview(all_text)
        res.matches = parse_match_lines(all_links, "all")
        html_parts = [all_html]
        (raw_dir / f"{pre}_all.txt").write_text(all_text)
        (raw_dir / f"{pre}_all.html").write_text(all_html)
        (raw_dir / f"{pre}_all_links.json").write_text(json.dumps(all_links, ensure_ascii=False, indent=1))
        res.raw_paths["all"] = str(raw_dir / f"{pre}_all.html")
        for tab in tabs:
            br.pacer.wait(DOMAIN)
            br.cdp.click(f'a:contains("{tab}")')
            time.sleep(4)
            if not br.wait_for_human_if_blocked():
                break
            tkey = tab.split()[0].lower()
            t_text = br.text()
            t_html = br.cdp.get_page_source()
            t_links = json.loads(br.cdp.evaluate(JS_GOTO_LINKS))
            (raw_dir / f"{pre}_{tkey}.txt").write_text(t_text)
            (raw_dir / f"{pre}_{tkey}.html").write_text(t_html)
            (raw_dir / f"{pre}_{tkey}_links.json").write_text(json.dumps(t_links, ensure_ascii=False, indent=1))
            res.raw_paths[tkey] = str(raw_dir / f"{pre}_{tkey}.html")
            res.matches += parse_match_lines(t_links, tkey)
            html_parts.append(t_html)
        res.urls = sorted({u for h in html_parts for u in extract_urls(h)})
        res.isbns = sorted({i for u in res.urls for i in isbns_in_url(u)})
        if is_empty(res):  # e.g. an interstitial page; never record "no evidence" as a success
            res.status = "blocked" if br.is_blocked() else "failed"
            res.error = "empty results page (no AI overview, no matches)"
    except Exception as e:  # keep going; the item is retried on the next run
        res.status = "failed"
        res.error = repr(e)[:500]
    return _finish(res, t0, br, captchas_before, store, photo, stage)


def _query_applied(br: Browser, query_text: str) -> bool:
    """True if the results page is the multisearch for `query_text` (the query is in the page), not the
    image-only page a human returns to with "back" after a block."""
    return query_text[:40] in br.cdp.get_page_source()


def is_empty(res: LensResult) -> bool:
    return not (res.ai_overview or res.matches)


def _wait_stable(br: Browser, timeout: float = 40) -> None:
    """Wait until the page text stops changing (AI overview streaming)."""
    deadline, last = time.monotonic() + timeout, ""
    while time.monotonic() < deadline:
        t = br.text()
        if t == last and len(t) > 600:
            return
        last = t
        time.sleep(3)


def _finish(res: LensResult, t0: float, br: Browser, c0: int, store: Store, photo: Photo,
            stage: str = STAGE) -> LensResult:
    res.seconds = round(time.monotonic() - t0, 1)
    res.captchas = br.captchas - c0
    if res.status == "ok":
        br.missed = 0
    store.put(photo.id, stage, VERSION, res, status=res.status)
    return res


def reparse_offline(res: LensResult, cfg: Config, variant: str = "") -> LensResult:
    """Rebuild a LensResult from the saved raw files (no browser)."""
    raw_dir = cfg.work_dir / "raw" / "lens"
    pid = _prefix(res.photo_id, variant)
    text = (raw_dir / f"{pid}_all.txt").read_text()
    out = res.model_copy(deep=True)
    out.ai_overview = extract_ai_overview(text)
    out.matches = parse_match_lines(json.loads((raw_dir / f"{pid}_all_links.json").read_text()), "all")
    htmls = [(raw_dir / f"{pid}_all.html").read_text()]
    for tkey in ("exact", "visual"):
        lp = raw_dir / f"{pid}_{tkey}_links.json"
        if lp.exists():
            out.matches += parse_match_lines(json.loads(lp.read_text()), tkey)
            htmls.append((raw_dir / f"{pid}_{tkey}.html").read_text())
    out.urls = sorted({u for h in htmls for u in extract_urls(h)})
    out.isbns = sorted({i for u in out.urls for i in isbns_in_url(u)})
    return out


# ---------------------------------------------------------------- AI Mode follow-up (free)

AIMODE_STAGE, AIMODE_VERSION = "aimode", 1
AIMODE_QUESTION = (
    "Identify every distinct physical book visible in this photo, for a library catalogue. "
    "For each book give exactly these lines: TITLE:, AUTHOR:, PUBLISHER:, YEAR: (only if printed and "
    "visible, else unknown), LANGUAGE:, VOLUMES: (volume numbers visible). Separate books with a line ---. "
    "No other text.")


def _wait_aimode_answer(br: Browser, timeout: float = 60) -> str:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        t = br.text()
        if "AI Mode reply for" in t:
            ans = t.split("AI Mode reply for", 1)[1]
            ans = ans.split("\n", 1)[1] if "\n" in ans else ""
            if ans == last and "TITLE:" in ans:  # stopped streaming
                return ans
            last = ans
        if br.is_blocked():
            return ""
        time.sleep(3)
    return last


def run_aimode(photo: Photo, br: Browser, cfg: Config, store: Store, redo: bool = False):
    from ..models import AiModeResult
    if not redo:
        cached = store.get(photo.id, AIMODE_STAGE, AIMODE_VERSION, AiModeResult)
        if cached:
            return cached
    raw_dir = cfg.work_dir / "raw" / "aimode"
    raw_dir.mkdir(parents=True, exist_ok=True)
    res = AiModeResult(photo_id=photo.id, question=AIMODE_QUESTION)
    t0, c0 = time.monotonic(), br.captchas
    try:
        br.pacer.wait(DOMAIN)
        br.cdp.open(START_URL)
        time.sleep(2.5)
        if not br.wait_for_human_if_blocked():
            res.status = "blocked"
        else:
            br.cdp.click('[aria-label="Search by image"]')
            time.sleep(1.5)
            br.cdp.select('input[type="file"]', timeout=10).send_file(str(Path(photo.norm_path).resolve()))
            if not _wait_results(br) and not (br.wait_for_human_if_blocked() and _wait_results(br, 20)):
                res.status, res.error = "failed", "lens results did not load"
            else:
                br.pacer.wait(DOMAIN)
                box = 'textarea[placeholder="Ask anything"]'
                br.cdp.click(box)
                time.sleep(1)
                br.cdp.type(box, AIMODE_QUESTION + "\n")
                time.sleep(8)
                if not br.wait_for_human_if_blocked():
                    res.status = "blocked"
                else:
                    res.answer = _wait_aimode_answer(br)
                    text = br.text()
                    (raw_dir / f"{photo.id}.txt").write_text(text)
                    res.raw_text_path = str(raw_dir / f"{photo.id}.txt")
                    shot = raw_dir / f"{photo.id}.png"
                    br.cdp.save_screenshot(str(shot))
                    res.screenshot_path = str(shot)
                    if "TITLE:" not in res.answer:
                        res.status, res.error = "failed", "no structured answer"
    except Exception as e:
        res.status, res.error = "failed", repr(e)[:500]
    res.seconds = round(time.monotonic() - t0, 1)
    res.captchas = br.captchas - c0
    store.put(photo.id, AIMODE_STAGE, AIMODE_VERSION, res, status=res.status)
    return res
