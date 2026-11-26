"""eBay (ebay.com, USD). Plain search by ISBN (or title + author), sorted by lowest price + shipping;
condition read from each card. Category/condition URL filters returned 0 results in the probe, so they
are not used. Items below the "Results matching fewer words" divider are ignored."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import quote_plus

from ..textutil import fold
from .base import Offer, SpikeBook, ensure_not_blocked, parse_price

NAME, BRAND, DOMAIN = "eBay", "ebay", "ebay.com"
LOGO_SELECTORS = ["#gh-logo", "#gh-la", 'a[aria-label*="eBay Home" i]', "header svg[aria-label*=eBay i]"]
ALLOW_OVERLAYS: list[str] = []
# hide ads; other-items sections are hidden by heading in prepare() (a generic "carousel" rule hid the cover)
EXTRA_CSS = (".srp-river-answer--REWRITE_START ~ li, .s-item__ad, [class*=x-ads], .x-sellercard-atf__ad, .vim-d-ads,"
             " [class*=x-store-information], [class*=ad-banner i] { display:none !important; }")

HIDE_SECTIONS_JS = """(() => { let n = 0;
  const heads = ['People who viewed this item also viewed', 'Similar Items', 'Similar items', 'Sponsored items',
                 'Explore related items', 'Find similar items from'];
  for (const h of document.querySelectorAll('h2, h3, h4, span, div')) {
    if (h.children.length > 3) continue;
    const t = (h.innerText || '').trim();
    if (!heads.some(x => t.startsWith(x))) continue;
    // climb to the largest ancestor that does not also hold the item itself (title / price), then hide it
    let sec = h;
    while (sec.parentElement && sec.parentElement !== document.body &&
           !sec.parentElement.querySelector('.x-price-primary, .x-item-title, h1')) sec = sec.parentElement;
    if (sec.querySelector('.x-price-primary, h1')) continue;  // never hide the item itself
    sec.style.display = 'none'; n++; }
  return n; })()"""


CARDS_JS = """(() => { const out = [];
  const divider = [...document.querySelectorAll('li, div, h2, h3, span')].find(e => /Results matching fewer words/i.test(e.innerText || '') && (e.innerText||'').length < 60);
  // only the results list: with 0 results eBay fills the page with recently viewed items (seen in M4)
  const root = document.querySelector('.srp-results, ul.srp-list') || document;
  if (/\b0 results found|No exact matches found/i.test((document.querySelector('.srp-controls__count-heading, h1') || {}).innerText || '')) return JSON.stringify([]);
  for (const c of root.querySelectorAll('li.s-card, li.s-item, div.s-card')) {
    if (divider && (divider.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
    const a = c.querySelector('a[href*="/itm/"]'); if (!a) continue;
    const q = s => (c.querySelector(s) || {}).innerText || '';
    const title = q('.s-card__title, .s-item__title, [role=heading]');
    if (!title || /^Shop on eBay/i.test(title)) continue;
    out.push({url: a.href.split('?')[0], title, price: q('.s-card__price, .s-item__price'),
              condition: q('.s-card__subtitle, .s-item__subtitle, .SECONDARY_INFO'), text: c.innerText.slice(0, 600)});
    if (out.length >= 40) break; }
  return JSON.stringify(out); })()"""


CONDITION_RE = re.compile(r"(Brand New|New \(Other\)|Pre-Owned|Used|Like New|Very Good|Good|Acceptable|Open Box|"
                          r"For parts or not working|New)\b")


def card_condition(text: str, title: str, subtitle: str = "") -> str:
    """The card's condition line ("Pre-Owned", "Brand New · Paperback"). Read line by line and skip the title:
    a title such as "Old South, New South" must not make a used copy "New" (bug found by the owner in M4)."""
    t0 = fold(title)[:25]
    for line in (l.strip() for l in (text or "").split("\n")):
        if not line or (t0 and fold(line)[:25] == t0) or (t0 and t0 in fold(line)):
            continue
        m = CONDITION_RE.match(line)
        if m:
            return m.group(1)
    m = CONDITION_RE.match((subtitle or "").strip())
    return m.group(1) if m else ""


def search_url(book: SpikeBook) -> str:
    q = book.isbn or f"{re.split(r'[:(]', book.title)[0].strip()} {book.author.split()[-1] if book.author else ''}"
    return f"https://www.ebay.com/sch/i.html?_nkw={quote_plus(q)}&_sop=15"


def find_offers(br, book: SpikeBook) -> list[Offer]:
    br.pacer.wait(DOMAIN)
    br.open(search_url(book))
    br.settle('li.s-card, li.s-item, .srp-save-null-search, .srp-controls__count-heading', 10, 1.5)
    ensure_not_blocked(br)
    offers = []
    for d in json.loads(br.js(CARDS_JS)):
        p = parse_price(d["price"], "USD")
        if not p or " to " in d["price"]:  # skip price ranges (multi-variation listings)
            continue
        cond = card_condition(d["text"], d["title"], d["condition"])
        offers.append(Offer(site=NAME, url=d["url"], price=p[0], currency=p[1], condition=cond,
                            title=d["title"].replace("New Listing", "").strip(),
                            extra={"pinned": bool(book.isbn), "text": d["text"][:400]}))
    return offers


PRIMARY_PRICE_JS = "(() => { const e = document.querySelector('.x-price-primary'); return e ? e.innerText : ''; })()"


def open_offer(br, offer: Offer) -> None:
    br.pacer.wait(DOMAIN)
    br.open(offer.url)
    br.settle('.x-price-primary', 10, 1.5)
    ensure_not_blocked(br)
    br.js(HIDE_SECTIONS_JS)
    # A seller abroad lists in GBP/EUR; the search card (and the line under the price) shows only a
    # "Approximately US $" conversion. The item's own price in its own currency is what we record (M4).
    txt = (br.js(PRIMARY_PRICE_JS) or "").split("\n")[0]
    p = parse_price(txt, "USD") if txt and "pprox" not in txt else None
    if p and (p[0], p[1]) != (offer.price, offer.currency):
        offer.extra["search_price"] = f"{offer.price} {offer.currency}"
        offer.price, offer.currency = p


def before_checks(br) -> None:
    """Late-loading "People who viewed this item also viewed" strips show competing prices: hide again."""
    br.js(HIDE_SECTIONS_JS)
