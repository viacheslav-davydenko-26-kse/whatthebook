"""Amazon (amazon.com, USD). Product page with the "All buying options" panel (AOD) filtered to used,
sorted by price + delivery. AOD only lists offers that ship to the current address (accepted).
By ISBN-10 when the book has an ISBN (pinned edition); else a books search, then the product pages of
the first matching print editions, whose publisher/year come from the product details."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import quote_plus

from .base import Offer, SpikeBook, ensure_not_blocked, page_edition, parse_price, title_matches

NAME, BRAND, DOMAIN = "Amazon", "amazon", "amazon.com"
LOGO_SELECTORS = ["#nav-logo-sprites", "#nav-logo", 'a[aria-label="Amazon"]']
ALLOW_OVERLAYS = ["#aod-container", "#all-offers-display", "#aod-background", "#nav-belt", "#navbar",
                  "#aod-offer-list", "#aod-pinned-offer", "[id^=aod-]"]

AOD_JS = r"""(() => { const out = [];
  const title = (document.querySelector('#aod-asin-title-text') || document.querySelector('#productTitle') || {}).innerText || '';
  const fmt = (document.querySelector('#aod-asin-subtitle') || document.querySelector('#productSubtitle') || {}).innerText || '';
  const author = ([...document.querySelectorAll('#bylineInfo .author a, #bylineInfo a')].map(a => a.innerText).join(', '));
  // The pinned (featured) offer at the top is a real offer and is NOT repeated in the list: in M4 it was
  // sometimes the cheapest used copy ("Used - Good $2.52" above a list starting at $24.97). Both are read;
  // conditions are checked later (a pinned "New" offer is rejected).
  const els = [...document.querySelectorAll('#aod-pinned-offer'), ...document.querySelectorAll('#aod-offer')];
  els.forEach((o, i) => {
    const cond = (o.querySelector('#aod-offer-heading') || {}).innerText || '';
    const ap = o.querySelector('.a-price');
    let price = ((ap && ap.querySelector('.a-offscreen')) || {}).textContent || '';
    if (!price.trim() && ap) {  // offscreen text is sometimes empty: rebuild from the visible parts
      const sym = (ap.querySelector('.a-price-symbol') || {}).textContent || '$';
      const whole = ((ap.querySelector('.a-price-whole') || {}).textContent || '').replace(/[^\d,]/g, '');
      const frac = ((ap.querySelector('.a-price-fraction') || {}).textContent || '00').replace(/\D/g, '');
      price = whole ? sym + whole + '.' + frac : (ap.innerText || '');
    }
    if (!o.id) return;
    o.setAttribute('data-wtb-idx', String(i));
    out.push({idx: String(i), condition: cond.replace(/\s+/g, ' ').trim(), price: price.trim(), title: title.trim(), format: fmt.trim(), author});
  });
  return JSON.stringify(out); })()"""

SEARCH_JS = r"""(() => JSON.stringify([...document.querySelectorAll('div[data-component-type="s-search-result"]')].slice(0, 12).map(e => ({
  asin: e.getAttribute('data-asin') || '', title: ((e.querySelector('h2') || {}).innerText || '').trim(),
  text: (e.innerText || '').slice(0, 600),
  links: [...e.querySelectorAll('a')].map(a => ({t: (a.innerText || '').trim(), href: a.href}))
           .filter(x => /^(Hardcover|Paperback|Mass Market Paperback|Library Binding)$/.test(x.t))}))))()"""

DETAILS_JS = r"""(() => { const d = document.querySelector('#detailBullets_feature_div, #productDetails_feature_div, #rich_product_information');
  return (d ? d.innerText : '') + '\n' + [...document.querySelectorAll('[id^=rpi-attribute-book_details]')].map(e => e.innerText.replace(/\n+/g, ' : ')).join('\n'); })()"""


def product_url(book: SpikeBook) -> str:
    if book.isbn10:
        return f"https://www.amazon.com/dp/{book.isbn10}?aod=1&condition=used"
    return f"https://www.amazon.com/s?k={quote_plus(book.title + ' ' + book.author)}&i=stripbooks"


def _aod_offers(br, url: str, pinned: bool) -> list[Offer]:
    br.pacer.wait(DOMAIN)
    br.open(url)
    br.settle('#productTitle, #aod-container, #nav-logo', 10, 0.5)
    ensure_not_blocked(br)
    if br.js("(() => /Looking for something\\?|Page Not Found/.test(document.title + document.body.innerText.slice(0, 400)))()"):
        return []  # Amazon has no product page for this ISBN

    def aod_count() -> int:
        return br.js("(() => document.querySelectorAll('#aod-offer .a-price').length)()") or 0

    def no_used() -> bool:
        """The panel has loaded and lists no offer for the used filter: Amazon marks the list itself
        (#aod-offer-list.aod-zero-offer-class) and there is no pinned offer with a price. Text such as
        "Didn't find what you were looking for?" is NOT used: it shows while offers are still loading,
        which in M4 turned a real offer into "none" (Mann und Frau)."""
        return bool(br.js("(() => !!document.querySelector('#aod-offer-list.aod-zero-offer-class')"
                          " && !document.querySelector('#aod-offer, #aod-pinned-offer .a-price'))()"))

    def pinned_only() -> bool:  # list loaded and empty, but the pinned offer at the top has a price
        return bool(br.js("(() => !!document.querySelector('#aod-offer-list.aod-zero-offer-class')"
                          " && !document.querySelector('#aod-offer') && !!document.querySelector('#aod-pinned-offer .a-price'))()"))

    # the AOD panel loads asynchronously, and ?aod=1 is sometimes ignored: then open it via its link
    for attempt in range(40):  # polls every 0.5 s, up to 20 s
        if aod_count() or no_used() or pinned_only():
            break
        if attempt in (10, 24):
            br.js("(() => { const a = document.querySelector('#aod-ingress-link, a[href*=\"aod=1\"], #buybox-see-all-buying-choices a,"
                  " .olp-text-box, #olpLinkWidget_feature_div a'); if (a) { a.click(); return 1; } return 0; })()")
        time.sleep(0.5)
    if no_used():
        return []
    if not aod_count() and not pinned_only():
        # no panel at all: only "none" if the page plainly has no used offers; otherwise fail loudly
        if not br.js("(() => /used from|Used -|Other Sellers|See All Buying Options|aod-ingress/i.test(document.body.innerHTML.slice(0, 2000000)))()"):
            return []
        raise RuntimeError("Amazon: all-offers panel did not open; not falling back to the buy box")
    # the panel is sorted by price + delivery and lazy-loads further pages: scroll it a few times
    n = br.js("(() => document.querySelectorAll('#aod-offer').length)()") or 0
    for _ in range(3):  # up to 3 more pages, stopping once a scroll loads nothing new
        br.js("(() => { const s = document.querySelector('#all-offers-display-scroller'); if (s) s.scrollTop = s.scrollHeight; return 1; })()")
        for _ in range(6):
            time.sleep(0.25)
            m = br.js("(() => document.querySelectorAll('#aod-offer').length)()") or 0
            if m > n:
                break
        if m <= n:
            break
        n = m
    ed = {} if pinned else page_edition(br.js(DETAILS_JS) or "")
    offers = []
    for d in json.loads(br.js(AOD_JS)):
        p = parse_price(d["price"], "USD")
        if not p:
            continue
        offers.append(Offer(site=NAME, url=url, price=p[0], currency=p[1], condition=d["condition"],
                            title=d["title"], author=d["author"], format=d["format"],
                            publisher=ed.get("publisher", ""), year=ed.get("year"),
                            extra={"aod_idx": d["idx"], "pinned": pinned,
                                   **({"isbn13": ed["isbn13"]} if ed.get("isbn13") else {})}))
    return offers


def find_offers(br, book: SpikeBook) -> list[Offer]:
    if book.isbn10:
        return _aod_offers(br, product_url(book), True)
    if book.isbn:
        return []  # 979 ISBN without an ISBN-10: no /dp/ page to pin; nothing searched
    br.pacer.wait(DOMAIN)
    br.open(product_url(book))
    br.settle('div[data-component-type="s-search-result"], .s-no-outline', 10, 0.8)
    ensure_not_blocked(br)
    surname = book.author.split()[-1].lower() if book.author else ""
    asins: list[str] = []
    for r in json.loads(br.js(SEARCH_JS)):
        if not title_matches(r["title"], book) or (surname and surname not in r["text"].lower()):
            continue
        for x in r["links"]:
            m = re.search(r"/dp/(\d{9}[\dX])", x["href"])
            if m and m.group(1) not in asins:
                asins.append(m.group(1))
        if re.fullmatch(r"\d{9}[\dX]", r["asin"]) and r["asin"] not in asins:
            asins.append(r["asin"])
    offers: list[Offer] = []
    for a in asins[:2]:
        offers += _aod_offers(br, f"https://www.amazon.com/dp/{a}?aod=1&condition=used", False)
    return offers


def open_offer(br, offer: Offer) -> None:
    """The AOD panel is open on the product page; bring the chosen offer into view inside the panel
    (the page header with logo, title and cover stays visible)."""
    if offer.url not in (br.cdp.get_current_url() or ""):
        br.pacer.wait(DOMAIN)
        br.open(offer.url)
        br.settle('#aod-offer, #aod-pinned-offer', 12, 1.0)
        ensure_not_blocked(br)
        for _ in range(3):  # the panel lazy-loads; the chosen offer may be further down
            if br.js("(() => document.querySelectorAll('#aod-offer').length)()"):
                break
            time.sleep(2)
        br.js("(() => { const s = document.querySelector('#all-offers-display-scroller'); if (s) s.scrollTop = s.scrollHeight; return 1; })()")
        time.sleep(1.5)
        br.js(AOD_JS)  # re-tag offers with data-wtb-idx
    idx = offer.extra.get("aod_idx", 0)
    br.js("(() => { const o = document.querySelector('[data-wtb-idx=\"%s\"]');"
          " if (o) o.scrollIntoView({block: 'center'}); return 1; })()" % idx)
    time.sleep(1)
