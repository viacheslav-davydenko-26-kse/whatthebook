"""Amazon (amazon.com, USD). Product page by ISBN-10 with the "All buying options" panel (AOD) filtered to
used, sorted by price + delivery. AOD only lists offers that ship to the current address (accepted)."""

from __future__ import annotations

import json
import time
from urllib.parse import quote_plus

from .base import Offer, SpikeBook, parse_price

NAME, BRAND, DOMAIN = "Amazon", "amazon", "amazon.com"
LOGO_SELECTORS = ["#nav-logo-sprites", "#nav-logo", 'a[aria-label="Amazon"]']
ALLOW_OVERLAYS = ["#aod-container", "#all-offers-display", "#aod-background", "#nav-belt", "#navbar",
                  "#aod-offer-list", "#aod-pinned-offer", "[id^=aod-]"]

AOD_JS = r"""(() => { const out = [];
  const title = (document.querySelector('#aod-asin-title-text') || document.querySelector('#productTitle') || {}).innerText || '';
  const fmt = (document.querySelector('#aod-asin-subtitle') || document.querySelector('#productSubtitle') || {}).innerText || '';
  const author = ([...document.querySelectorAll('#bylineInfo .author a, #bylineInfo a')].map(a => a.innerText).join(', '));
  document.querySelectorAll('#aod-offer').forEach((o, i) => {  // list offers only (the pinned one repeats a featured offer)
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
    out.push({idx: i, condition: cond.replace(/\s+/g, ' ').trim(), price: price.trim(), title: title.trim(), format: fmt.trim(), author});
  });
  return JSON.stringify(out); })()"""


def product_url(book: SpikeBook) -> str:
    if book.isbn10:
        return f"https://www.amazon.com/dp/{book.isbn10}?aod=1&condition=used"
    return f"https://www.amazon.com/s?k={quote_plus(book.title + ' ' + book.author)}&i=stripbooks"


def find_offers(br, book: SpikeBook) -> list[Offer]:
    br.pacer.wait(DOMAIN)
    url = product_url(book)
    br.open(url)
    time.sleep(4)
    br.wait_for_human_if_blocked()
    # the AOD panel loads asynchronously, and ?aod=1 is sometimes ignored: then open it via its link
    def aod_count() -> int:
        return br.js("(() => document.querySelectorAll('#aod-offer .a-price').length)()") or 0
    for attempt in range(12):
        if aod_count():
            break
        if attempt in (3, 7):
            br.js("(() => { const a = document.querySelector('#aod-ingress-link, a[href*=\"aod=1\"], #buybox-see-all-buying-choices a,"
                  " .olp-text-box, #olpLinkWidget_feature_div a'); if (a) { a.click(); return 1; } return 0; })()")
        time.sleep(2)
    if not aod_count():
        raise RuntimeError("Amazon: all-offers panel did not open; not falling back to the buy box")
    # the panel is sorted by price + delivery and lazy-loads further pages: scroll it a few times
    for _ in range(3):
        br.js("(() => { const s = document.querySelector('#all-offers-display-scroller'); if (s) s.scrollTop = s.scrollHeight; return 1; })()")
        time.sleep(1.5)
    offers = []
    for d in json.loads(br.js(AOD_JS)):
        p = parse_price(d["price"], "USD")
        if not p:
            continue
        offers.append(Offer(site=NAME, url=url, price=p[0], currency=p[1], condition=d["condition"],
                            title=d["title"], author=d["author"], format=d["format"], extra={"aod_idx": d["idx"]}))
    return offers


def open_offer(br, offer: Offer) -> None:
    """The AOD panel is already open on the product page; dismiss the address popover and bring the
    chosen offer into view inside the panel (the page header with logo, title and cover stay visible)."""
    if offer.url not in (br.cdp.get_current_url() or ""):
        br.pacer.wait(DOMAIN)
        br.open(offer.url)
        time.sleep(7)
    idx = offer.extra.get("aod_idx", 0)
    br.js("(() => { const o = document.querySelector('[data-wtb-idx=\"%s\"]');"
                    " if (o) o.scrollIntoView({block: 'center'}); return 1; })()" % idx)
    time.sleep(1)
