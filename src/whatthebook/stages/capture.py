"""Stages 5-6 (spike form): find the cheapest qualifying used offer per site, open it, clean the page,
check that price/title/logo are visible and nothing covers the page, then save a JPEG screenshot."""

from __future__ import annotations

import csv
import io
import re
import time
import unicodedata
from importlib import import_module
from pathlib import Path

from PIL import Image

from ..browser import Browser
from ..fsutil import atomic_path
from ..sites.base import Checks, Offer, SpikeBook, clean_page, highlight_price, matches_book, run_checks

SITE_MODULES = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]


TRANSLIT = str.maketrans({"ł": "l", "Ł": "L", "ß": "ss", "ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE",
                          "đ": "d", "Đ": "D", "œ": "oe", "Œ": "OE"})


def slug(title: str, max_len: int = 60) -> str:
    t = unicodedata.normalize("NFKD", title.translate(TRANSLIT))
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.split(r"[:(\[]", t)[0]
    words = re.findall(r"[A-Za-z0-9]+", t)
    s = "_".join(w.capitalize() if w.islower() else w for w in words)
    return s[:max_len].rstrip("_") or "Book"


def save_jpeg(br: Browser, path: Path) -> None:
    tmp = path.with_suffix(".png")
    br.cdp.save_screenshot(str(tmp))
    with atomic_path(path) as dst:
        Image.open(tmp).convert("RGB").save(dst, "JPEG", quality=85)
    tmp.unlink()


def capture_site(br: Browser, site_name: str, book: SpikeBook, out_dir: Path, slot: int,
                 raw_dir: Path) -> dict:
    site = import_module(f"whatthebook.sites.{site_name}")
    row = {"book": book.key, "site": site.NAME, "status": "", "offers_seen": 0, "offers_ok": 0,
           "price": "", "currency": "", "condition": "", "url": "", "file": "", "visible_price": "",
           "price_in_view": "", "title_in_view": "", "logo_in_view": "", "no_overlay": "", "no_captcha": "",
           "overlays": "", "ships_note": "", "rejected_examples": "", "captchas": 0, "seconds": 0.0}
    t0, c0 = time.monotonic(), br.captchas
    try:
        offers = site.find_offers(br, book)
        (raw_dir / f"{book.key}_{site_name}_search.html").write_text(br.cdp.get_page_source())
        row["offers_seen"] = len(offers)
        good, rejected = [], []
        for o in offers:
            ok, why = matches_book(o, book)
            (good if ok else rejected).append(o if ok else f"{o.price} {why}")
        row["offers_ok"] = len(good)
        row["rejected_examples"] = " | ".join(rejected[:3])
        if not good:
            row["status"] = "none"
            return row
        good.sort(key=lambda o: o.price)
        for attempt, offer in enumerate(good[:2]):
            site.open_offer(br, offer)
            clicked = clean_page(br, getattr(site, "EXTRA_CSS", ""))
            checks = run_checks(br, offer, book, site.BRAND, site.LOGO_SELECTORS, site.ALLOW_OVERLAYS)
            if not checks.ok:  # re-clean once (late popups), then re-check
                time.sleep(2)
                clicked += clean_page(br, getattr(site, "EXTRA_CSS", ""))
                checks = run_checks(br, offer, book, site.BRAND, site.LOGO_SELECTORS, site.ALLOW_OVERLAYS)
            if checks.price_in_view:
                highlight_price(br)
                time.sleep(0.3)
            name = f"{slug(book.title)}-{site.NAME.replace(' ', '')}-{slot}.jpg"
            path = out_dir / name
            save_jpeg(br, path)
            (raw_dir / f"{book.key}_{site_name}_item.html").write_text(br.cdp.get_page_source())
            _fill(row, offer, checks, path)
            row["cookie_clicks"] = ",".join(clicked)
            if checks.ok:
                row["status"] = "ok"
                break
            row["status"] = "checks_failed"
    except Exception as e:
        row["status"] = "error"
        row["rejected_examples"] = repr(e)[:300]
    finally:
        row["captchas"] = br.captchas - c0
        row["seconds"] = round(time.monotonic() - t0, 1)
    return row


def _fill(row: dict, offer: Offer, checks: Checks, path: Path) -> None:
    row.update({"price": f"{offer.price:.2f}", "currency": offer.currency, "condition": offer.condition,
                "url": offer.url, "file": str(path), "visible_price": checks.price_text,
                "price_in_view": checks.price_in_view, "title_in_view": checks.title_in_view,
                "logo_in_view": checks.logo_in_view, "no_overlay": checks.no_overlay,
                "no_captcha": checks.no_captcha, "edition_ok": checks.edition_ok,
                "overlays": "; ".join(checks.overlays[:3]),
                "ships_note": offer.ships_note})


def write_csv(rows: list[dict], path: Path) -> None:
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def screenshot_for_check(img_path: Path) -> bytes:  # small preview helper for reports
    im = Image.open(img_path)
    im.thumbnail((800, 800))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=70)
    return buf.getvalue()
