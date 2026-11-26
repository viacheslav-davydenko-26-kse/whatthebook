"""AbeBooks (abebooks.com, USD). Search results sorted by lowest price, used only; then the item page.
By ISBN when the book has one (pinned edition), else by title + author (publisher/year read per listing)."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import urlencode

from ..textutil import norm_lang
from .base import Offer, SpikeBook, ensure_not_blocked, parse_price

NAME, BRAND, DOMAIN = "AbeBooks", "abebooks", "abebooks.com"
LOGO_SELECTORS = ['a[href="https://www.abebooks.com/"] img', 'header a[aria-label*="AbeBooks" i]']
ALLOW_OVERLAYS: list[str] = []
USED_FILTER = "100121503"  # AbeBooks refinement id for "used" (observed in the M2 probe)

LISTINGS_JS = """(() => { const out = [];
  for (const a of document.querySelectorAll('[data-test-id=listing-title-link]')) {
    let c = a; for (let i = 0; i < 12 && c; i++) { if (c.querySelector && c.querySelector('[data-test-id=listing-price]')) break; c = c.parentElement; }
    if (!c) continue;
    const q = s => (c.querySelector(s) || {}).innerText || '';
    out.push({url: a.href, title: q('[data-test-id=listing-title]') || a.innerText, author: q('[data-test-id=listing-author]'),
              price: q('[data-test-id=listing-price]'), condition: q('[data-test-id=listing-condition]'), text: c.innerText.slice(0, 1500)});
    if (out.length >= 40) break; }
  return JSON.stringify(out); })()"""


def search_url(book: SpikeBook) -> str:
    q = {"sortby": "17", "n": USED_FILTER}
    if book.isbn:
        q["isbn"] = book.isbn
    else:
        q["tn"], q["an"] = re.split(r"[:(]", book.title)[0].strip(), book.author
    return "https://www.abebooks.com/servlet/SearchResults?" + urlencode(q)


def parse_listings(items: list[dict], pinned: bool) -> list[Offer]:
    offers = []
    for d in items:
        p = parse_price(d["price"], "USD")
        if not p:
            continue
        pub = re.search(r"Published by ([^,\n]+),?\s*(\d{4})?", d["text"])
        fmt = re.search(r"\b(softcover|hardcover|paperback)\b", d["text"], re.I)
        ship = re.search(r"This item doesn.t ship to [^\n]+", d["text"])
        isbn = re.search(r"ISBN[^\n]{0,30}?(97[89]\d{10})", d["text"].replace("\n", " "))
        lang = re.search(r"Language:\s*([A-Za-z]+)", d["text"])
        offers.append(Offer(site=NAME, url=d["url"], price=p[0], currency=p[1],
                            condition=d["condition"].replace("Condition:", "").strip(),
                            title=d["title"], author=d["author"], publisher=pub.group(1).strip() if pub else "",
                            year=int(pub.group(2)) if pub and pub.group(2) else None,
                            format=fmt.group(1).title() if fmt else "", ships_note=ship.group(0) if ship else "",
                            extra={"pinned": pinned, "text": d["text"][:400],
                                   "language": norm_lang(lang.group(1)) if lang else "",
                                   **({"isbn13": isbn.group(1)} if isbn else {})}))
    return offers


def find_offers(br, book: SpikeBook) -> list[Offer]:
    br.pacer.wait(DOMAIN)
    br.open(search_url(book))
    br.settle('[data-test-id=listing-title-link], #srp-no-results, .no-results', 10)
    ensure_not_blocked(br)
    return parse_listings(json.loads(br.js(LISTINGS_JS)), bool(book.isbn))


def open_offer(br, offer: Offer) -> None:
    br.pacer.wait(DOMAIN)
    br.open(offer.url)
    br.settle('#book-price, [data-test-id*=price], h1', 10)
    ensure_not_blocked(br)
