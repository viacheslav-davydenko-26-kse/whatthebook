"""AbeBooks (abebooks.com, USD). Search results sorted by lowest price, used only; then the item page."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import urlencode

from .base import Offer, SpikeBook, parse_price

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
        q["tn"], q["an"] = book.title, book.author
    return "https://www.abebooks.com/servlet/SearchResults?" + urlencode(q)


def find_offers(br, book: SpikeBook) -> list[Offer]:
    br.pacer.wait(DOMAIN)
    br.open(search_url(book))
    time.sleep(5)
    br.wait_for_human_if_blocked()
    offers = []
    for d in json.loads(br.js(LISTINGS_JS)):
        p = parse_price(d["price"], "USD")
        if not p:
            continue
        pub = re.search(r"Published by ([^,\n]+),?\s*(\d{4})?", d["text"])
        fmt = re.search(r"\b(SOFTCOVER|HARDCOVER|PAPERBACK)\b", d["text"])
        ship = re.search(r"This item doesn.t ship to [^\n]+", d["text"])
        offers.append(Offer(site=NAME, url=d["url"], price=p[0], currency=p[1], condition=d["condition"].replace("Condition:", "").strip(),
                            title=d["title"], author=d["author"], publisher=pub.group(1).strip() if pub else "",
                            year=int(pub.group(2)) if pub and pub.group(2) else None,
                            format=fmt.group(1).title() if fmt else "", ships_note=ship.group(0) if ship else ""))
    return offers


def open_offer(br, offer: Offer) -> None:
    br.pacer.wait(DOMAIN)
    br.open(offer.url)
    time.sleep(5)
    br.wait_for_human_if_blocked()
