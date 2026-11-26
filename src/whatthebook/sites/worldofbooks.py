"""World of Books (worldofbooks.com/en-gb, GBP). Search -> product page; the product page shows one
condition at a time with a price. Used conditions are selected on the page when offered.
By ISBN (cards carry data-ean) when the book has one; else title + author, with the edition
(publisher, year, ISBN) read from the product page."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import quote_plus

from .base import Offer, SpikeBook, ensure_not_blocked, page_edition, parse_price

NAME, BRAND, DOMAIN = "World of Books", "world of books", "worldofbooks.com"
LOGO_SELECTORS = ['a.header__heading-link img', 'header a[href="/en-gb"] img', 'header img[alt*="World of Books" i]']
ALLOW_OVERLAYS: list[str] = []
USED_CONDITIONS = ["Very Good", "Good", "Well Read", "Acceptable"]

CARDS_JS = """(() => JSON.stringify([...document.querySelectorAll('[data-product-url]')].slice(0, 12).map(e => {
  let c = e; for (let i = 0; i < 6 && c; i++) { if ((c.innerText || '').match(/£\\s?\\d/)) break; c = c.parentElement; }
  return {url: e.getAttribute('data-product-url'), ean: e.getAttribute('data-ean'), text: c ? c.innerText.slice(0, 400) : ''}; })))()"""

PRODUCT_JS = """(() => {
  const title = (document.querySelector('h1') || {}).innerText || '';
  const body = document.body.innerText;
  const cond = (body.match(/Condition\\s*-\\s*([A-Za-z ]+)/) || [])[1] || '';
  const opts = [...document.querySelectorAll('input[type=radio], button, label, [role=radio], option')]
      .map(e => (e.innerText || e.value || e.getAttribute('aria-label') || '').trim()).filter(t => t && t.length < 60);
  const priceEl = [...document.querySelectorAll('main *')].find(e => e.children.length === 0 && /^£\\s?\\d/.test((e.innerText||'').trim()));
  return JSON.stringify({title, cond: cond.trim(), price: priceEl ? priceEl.innerText.trim() : '', opts, body: body.slice(0, 20000)}); })()"""

CLICK_COND_JS = """(() => { for (const e of document.querySelectorAll('input[type=radio], button, label, [role=radio]')) {
  if ((e.innerText || e.value || e.getAttribute('aria-label') || '').trim() === %s) { e.click(); return 1; } } return 0; })()"""


def find_offers(br, book: SpikeBook) -> list[Offer]:
    br.pacer.wait(DOMAIN)
    q = book.isbn or f"{re.split(r'[:(]', book.title)[0].strip()} {book.author}"
    br.open(f"https://www.worldofbooks.com/en-gb/search?q={quote_plus(q)}")
    br.settle('[data-product-url]', 8, 1.0)
    ensure_not_blocked(br)
    cards = json.loads(br.js(CARDS_JS))
    pinned = bool(book.isbn)
    if pinned:
        cards = [c for c in cards if c.get("ean") == book.isbn]  # another edition's card is not this book
    else:
        surname = book.author.split()[-1].lower() if book.author else ""
        cards = [c for c in cards if not surname or surname in c["text"].lower()]
    offers = []
    for c in cards[:2]:
        br.pacer.wait(DOMAIN)
        br.open(c["url"])
        br.settle('main h1', 10, 1.0)
        ensure_not_blocked(br)
        d = json.loads(br.js(PRODUCT_JS))
        ed = page_edition(d["body"])
        for cond in [d["cond"]] + [o for o in d["opts"] if o in USED_CONDITIONS and o != d["cond"]]:
            if cond != d["cond"]:
                br.js(CLICK_COND_JS % json.dumps(cond))
                time.sleep(2)
                d = json.loads(br.js(PRODUCT_JS))
            p = parse_price(d["price"], "GBP")
            if p:
                offers.append(Offer(site=NAME, url=c["url"], price=p[0], currency=p[1], condition=d["cond"] or cond,
                                    title=d["title"], publisher=ed.get("publisher", ""), year=ed.get("year"),
                                    extra={"condition_choice": cond, "pinned": pinned,
                                           **({"isbn13": ed["isbn13"]} if ed.get("isbn13") else {})}))
    return offers


def open_offer(br, offer: Offer) -> None:
    br.pacer.wait(DOMAIN)
    br.open(offer.url)
    br.settle('main h1', 10, 1.0)
    ensure_not_blocked(br)
    cond = offer.extra.get("condition_choice", "")
    if cond:
        br.js(CLICK_COND_JS % json.dumps(cond))
        time.sleep(2)
