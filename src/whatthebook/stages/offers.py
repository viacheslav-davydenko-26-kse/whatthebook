"""Stages 5-6 for the catalogue: per book, visit the sites in priority order until 3 have a qualifying
used offer; for each, open the cheapest offer, clean the page, run the checks and save the screenshot.

Every attempt is cached as a SiteAttempt under (book_id, "offers:<site>"). `ok` and `none` are final for
the current STAGE version; `blocked` and `error` are retried on the next run (never "no offers").
See docs/stages/offers-capture.md."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path

from ..browser import Browser, PageLoadError
from ..models import Book, Photo, PriceVerdict, SiteAttempt
from ..sites.base import (Offer, SiteBlocked, SiteBook, clean_page, edition_compatible, highlight_price,
                          matches_book, page_edition, run_checks)
from ..store import Store
from ..textutil import to_isbn10
from . import ingest as ingest_stage
from .capture import save_jpeg, slug
from .cover import COVER_RECT_JS, MATCH_INLIERS, cover_inliers

STAGE_PREFIX, VERSION = "offers:", 1
PRICED_STATUSES = ("auto", "auto_flagged", "accepted")
DEFAULT_SITES = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]

NOTE_EDITION = "видання не підтверджено"  # flagged book: edition is Google's best guess, not yet owner-checked
VERDICT_PREFIX, VERDICT_VERSION = "verdict:", 1  # owner's proof-sheet verdicts, per (book_id, "verdict:<site>")
NOTE_NO_YEAR = "рік у пропозиції не вказано"


def site_book(book: Book) -> SiteBook:
    return SiteBook(key=book.id, title=book.title, author=book.author, isbn=book.isbn,
                    isbn10=to_isbn10(book.isbn), publisher=book.publisher, year=book.year,
                    year_certain=book.year_certain, language=book.language)


def book_slugs(books: list[Book]) -> dict[str, str]:
    """`Title_Slug` per book id; a repeated slug gets `_2`, `_3` in list order (stable across runs)."""
    seen: dict[str, int] = {}
    out = {}
    for b in books:
        s = slug(b.title)
        seen[s] = seen.get(s, 0) + 1
        out[b.id] = s if seen[s] == 1 else f"{s}_{seen[s]}"
    return out


def photo_paths(book: Book, store: Store) -> list[str]:
    out = []
    for pid in book.photo_ids:
        p = store.get(pid.split("#")[0], ingest_stage.STAGE, ingest_stage.VERSION, Photo)
        if p:
            out.append(p.norm_path)
    return out


def _unpinned_note(offer: Offer) -> list[str]:
    return [NOTE_NO_YEAR] if not offer.extra.get("pinned") and not offer.year and not offer.publisher else []


def attempt_site(br: Browser, site_name: str, book: Book, file_stem: str, slot: int, dirs: dict[str, Path],
                 photos: list[str]) -> SiteAttempt:
    site = import_module(f"whatthebook.sites.{site_name}")
    sb = site_book(book)
    a = SiteAttempt(book_id=book.id, site=site_name, pinned_isbn=book.isbn,
                    attempted_at=datetime.now(timezone.utc))
    t0, c0 = time.monotonic(), br.captchas
    raw = dirs["raw"] / book.id  # work/raw/offers/<book_id>/<site>_search.html, _item.html, _error.html
    raw.mkdir(parents=True, exist_ok=True)
    try:
        offers = site.find_offers(br, sb)
        (raw / f"{site_name}_search.html").write_text(br.cdp.get_page_source() or "")
        a.offers_seen = len(offers)
        good: list[Offer] = []
        for o in offers:
            ok, why = matches_book(o, sb)
            if ok:
                good.append(o)
            elif len(a.rejected) < 6:
                a.rejected.append(f"{o.price} {o.currency} {why}")
        a.offers_ok = len(good)
        if not good:
            a.status = "none"
            return a
        good.sort(key=lambda o: o.price)
        for offer in good[:2]:  # the cheapest, then the next-cheapest once (stage 6 rule)
            site.open_offer(br, offer)
            extra_css = getattr(site, "EXTRA_CSS", "")
            clean_page(br, extra_css)
            checks = _checks(br, site, offer, sb)
            if not checks.ok:  # re-clean once (late popups), then re-check
                time.sleep(2)
                clean_page(br, extra_css)
                checks = _checks(br, site, offer, sb)
            if checks.price_in_view:
                highlight_price(br)
                time.sleep(0.3)
            rect = json.loads(br.js(COVER_RECT_JS) or "null")
            name = f"{file_stem}-{site.NAME.replace(' ', '')}-{slot}.jpg"
            path = (dirs["screens"] if checks.ok else dirs["rejected"]) / name
            if not checks.ok:
                path = path.with_name(f"{path.stem}_{len(a.failed_screenshots) + 1}.jpg")
            save_jpeg(br, path)
            (raw / f"{site_name}_item.html").write_text(br.cdp.get_page_source() or "")
            if checks.ok:
                a.status = "ok"
                a.price, a.currency, a.condition, a.url = f"{offer.price:.2f}", offer.currency, offer.condition, offer.url
                a.offer_title, a.offer_publisher, a.offer_year = offer.title[:200], offer.publisher, offer.year
                a.screenshot, a.visible_price = str(path), checks.price_text
                a.checks = {k: v for k, v in checks.model_dump().items() if isinstance(v, bool)}
                a.cover_inliers = cover_inliers(path, rect, photos)
                a.notes = _unpinned_note(offer)
                if offer.ships_note:
                    a.notes.append(offer.ships_note)
                return a
            a.failed_screenshots.append(str(path))
            failed = [k for k, v in checks.model_dump().items() if isinstance(v, bool) and not v]
            a.notes.append(f"capture failed at {offer.price} {offer.currency}: {', '.join(failed)}"
                           + (f" ({'; '.join(checks.overlays[:2])})" if checks.overlays else ""))
        a.status = "none"  # qualifying offers existed but none passed capture (listed in notes)
        a.notes.append("capture_failed")
    except SiteBlocked as e:
        a.status, a.error = "blocked", str(e)
    except PageLoadError as e:
        a.status, a.error = "error", f"page load: {e}"[:300]
    except (ConnectionRefusedError, ConnectionResetError, BrokenPipeError):
        raise  # the browser is gone (window closed / crashed): stop the run, nothing is cached for it
    except Exception as e:  # noqa: BLE001 - any site failure is recorded and retried, never "none"
        if "Connect call failed" in repr(e):
            raise
        a.status, a.error = "error", repr(e)[:300]
    finally:
        if a.status in ("error", "blocked"):  # keep what the page looked like, for diagnosis
            try:
                shot = dirs["rejected"] / f"{file_stem}-{site.NAME.replace(' ', '')}-{a.status}.jpg"
                save_jpeg(br, shot)
                a.failed_screenshots.append(str(shot))
                (raw / f"{site_name}_{a.status}.html").write_text(br.cdp.get_page_source() or "")
            except Exception:  # noqa: BLE001
                pass
        if a.status in ("ok", "none"):
            br.missed = 0
        a.captchas = br.captchas - c0
        a.seconds = round(time.monotonic() - t0, 1)
    return a


def _checks(br: Browser, site, offer: Offer, sb: SiteBook):
    if hasattr(site, "before_checks"):
        site.before_checks(br)
        time.sleep(0.5)
    checks = run_checks(br, offer, sb, site.BRAND, site.LOGO_SELECTORS, site.ALLOW_OVERLAYS)
    if not offer.extra.get("pinned"):
        # an unpinned offer must also pass the edition rules against the item page's own details
        ed = page_edition(br.text())
        o2 = offer.model_copy(update={"publisher": ed.get("publisher") or offer.publisher,
                                      "year": ed.get("year") or offer.year,
                                      "extra": {**offer.extra, **({"isbn13": ed["isbn13"]} if ed.get("isbn13") else {})}})
        ok, _ = edition_compatible(o2, sb)
        checks.edition_ok = checks.edition_ok and ok
    return checks


def run_book(br: Browser, book: Book, store: Store, sites: list[str], file_stem: str, dirs: dict[str, Path],
             redo: bool = False, want: int = 3, log: Callable[[str], None] = print) -> list[SiteAttempt]:
    """Sites in priority order until `want` have an ok offer. Cached ok/none attempts are reused."""
    attempts: list[SiteAttempt] = []
    photos = photo_paths(book, store)
    n_ok = 0
    for site_name in sites:
        if n_ok >= want:
            break
        stage = STAGE_PREFIX + site_name
        cached = None if redo else store.get_any(book.id, stage, VERSION, SiteAttempt)
        if cached and cached.status in ("ok", "none", "exception"):
            a = cached
        else:
            a = attempt_site(br, site_name, book, file_stem, n_ok + 1, dirs, photos)
            store.put(book.id, stage, VERSION, a, status=a.status)
            log(f"  {site_name:12} {a.status:7} {a.price} {a.currency} seen={a.offers_seen} ok={a.offers_ok} "
                f"cover={a.cover_inliers} {a.seconds}s {a.error[:100]} {'; '.join(a.notes)[:120]}")
        attempts.append(a)
        n_ok += a.status == "ok"
        if getattr(br, "give_up", False):
            break
    return attempts


# ---------------------------------------------------------------- report

def edition_confirmed(store: Store, attempts: list[SiteAttempt], want: int = 3) -> bool:
    """The owner accepted every price of the book in the proof sheet (photo next to each shop page), for the
    offers still in use: that confirms the edition Google chose. A changed offer needs a new verdict."""
    used = [a for a in attempts if a.status == "ok"][:want]
    for a in used:
        v = store.get_any(a.book_id, VERDICT_PREFIX + a.site, VERDICT_VERSION, PriceVerdict)
        if v is None or not v.accepted or (v.price, v.currency, v.url) != (a.price, a.currency, a.url):
            return False
    return bool(used)


def book_outcome(book: Book, attempts: list[SiteAttempt], sites: list[str], want: int = 3,
                 confirmed: bool = False) -> dict:
    ok = [a for a in attempts if a.status == "ok"]
    pending = [a for a in attempts if a.status in ("blocked", "error")]
    tried = {a.site for a in attempts}
    if len(ok) >= want:
        outcome = "priced"
    elif pending:
        outcome = "pending_retry"  # a blocked/error site may still have an offer
    elif not ok:
        outcome = "no_offers"
    else:
        outcome = "priced_partial"
    notes: list[str] = []
    if book.status == "auto_flagged" and not confirmed:
        notes.append(NOTE_EDITION)
    if ok and len(ok) < want and not pending:
        notes.append(f"пропозицій: {len(ok)} з {want}")
    for a in ok:
        notes += [n for n in a.notes if n == NOTE_NO_YEAR and n not in notes]
    return {"book": book, "outcome": outcome, "ok": ok, "pending": pending,
            "not_needed": [s for s in sites if s not in tried], "notes": notes, "confirmed": confirmed}


def cover_summary(ok: list[SiteAttempt]) -> str:
    vals = [a.cover_inliers for a in ok if a.cover_inliers is not None]
    if not vals:
        return "no cover image"
    return f"match ({max(vals)})" if max(vals) >= MATCH_INLIERS else f"no match (max {max(vals)})"


def fix_slots(book_attempts: list[SiteAttempt], store: Store, want: int = 3) -> None:
    """Make the `<slot>` in each used screenshot's name equal its final price column (a site retried
    after a block may have moved ahead of the others)."""
    for i, a in enumerate([a for a in book_attempts if a.status == "ok"][:want], 1):
        p = Path(a.screenshot)
        m = re.match(r"(.*)-(\d)$", p.stem)
        if not m or int(m.group(2)) == i:
            continue
        new = p.with_name(f"{m.group(1)}-{i}{p.suffix}")
        if p.exists() and not new.exists():
            p.rename(new)
            a.screenshot = str(new)
            store.put(a.book_id, STAGE_PREFIX + a.site, VERSION, a, status=a.status)
