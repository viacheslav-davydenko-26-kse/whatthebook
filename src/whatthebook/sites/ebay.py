"""eBay (ebay.com, USD). Plain search by ISBN (or title + author), sorted by lowest price + shipping;
condition read from each card. Category/condition URL filters returned 0 results in the probe, so they
are not used. Items below the "Results matching fewer words" divider are ignored."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import quote_plus

from .base import Offer, SpikeBook, parse_price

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
    let sec = h; for (let i = 0; i < 6 && sec.parentElement; i++) {
      if (sec.parentElement.querySelector('img') && sec.parentElement.getBoundingClientRect().height > 80) { sec = sec.parentElement; break; }
      sec = sec.parentElement; }
    if (sec.querySelector('.x-price-primary, h1')) continue;  // never hide the item itself
    sec.style.display = 'none'; n++; }
  return n; })()"""


CARDS_JS = """(() => { const out = [];
  const divider = [...document.querySelectorAll('li, div, h2, h3, span')].find(e => /Results matching fewer words/i.test(e.innerText || '') && (e.innerText||'').length < 60);
  for (const c of document.querySelectorAll('li.s-card, li.s-item, div.s-card')) {
    if (divider && (divider.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
    const a = c.querySelector('a[href*="/itm/"]'); if (!a) continue;
    const q = s => (c.querySelector(s) || {}).innerText || '';
    const title = q('.s-card__title, .s-item__title, [role=heading]');
    if (!title || /^Shop on eBay/i.test(title)) continue;
    out.push({url: a.href.split('?')[0], title, price: q('.s-card__price, .s-item__price'),
              condition: q('.s-card__subtitle, .s-item__subtitle, .SECONDARY_INFO'), text: c.innerText.slice(0, 600)});
    if (out.length >= 40) break; }
  return JSON.stringify(out); })()"""


def search_url(book: SpikeBook) -> str:
    q = book.isbn or f"{book.title} {book.author}"
    return f"https://www.ebay.com/sch/i.html?_nkw={quote_plus(q)}&_sop=15"


def find_offers(br, book: SpikeBook) -> list[Offer]:
    br.pacer.wait(DOMAIN)
    br.open(search_url(book))
    time.sleep(6)
    br.wait_for_human_if_blocked()
    offers = []
    for d in json.loads(br.js(CARDS_JS)):
        p = parse_price(d["price"], "USD")
        if not p or " to " in d["price"]:  # skip price ranges (multi-variation listings)
            continue
        # condition: eBay's subtitle slot sometimes holds shipping text; read the condition from the card
        cm = re.search(r"\b(Brand New|New \(Other\)|New|Pre-Owned|Used|Like New|Very Good|Good|Acceptable)\b", d["text"])
        cond = cm.group(1) if cm else d["condition"]
        offers.append(Offer(site=NAME, url=d["url"], price=p[0], currency=p[1], condition=cond,
                            title=d["title"].replace("New Listing", "").strip()))
    return offers


def open_offer(br, offer: Offer) -> None:
    br.pacer.wait(DOMAIN)
    br.open(offer.url)
    time.sleep(6)
    br.wait_for_human_if_blocked()
    br.js(HIDE_SECTIONS_JS)
