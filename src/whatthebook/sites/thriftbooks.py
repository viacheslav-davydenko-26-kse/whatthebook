"""ThriftBooks (thriftbooks.com, USD). ISBN search redirects to the item page; offers come from the page's
condition picker (JSON-LD as a fallback). The cheapest used condition is then selected in the picker so
the visible price matches. Without an ISBN: title + author search, the first matching work page, and its
edition details (publisher, ISBN13) are checked against the book."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import quote_plus

from .base import Offer, SpikeBook, ensure_not_blocked, page_edition, parse_price, title_matches

NAME, BRAND, DOMAIN = "ThriftBooks", "thriftbooks", "thriftbooks.com"
LOGO_SELECTORS = ['header a[href="/"] img', 'img[alt*="ThriftBooks" i]', 'a[aria-label*="ThriftBooks" i]']
ALLOW_OVERLAYS: list[str] = []

LD_JS = """(() => { const out = [];
  for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
    try { const d = JSON.parse(s.textContent); const items = Array.isArray(d) ? d : [d];
      for (const it of items) { if (it['@type'] === 'Book' || it.offers) out.push(it); } } catch (e) {} }
  const title = (document.querySelector('h1') || {}).innerText || '';
  return JSON.stringify({title, ld: out}); })()"""

CONDITIONS_JS = """(() => JSON.stringify([...document.querySelectorAll('button[role=radio][class*=conditionOption]')].map((e, i) => {
  e.setAttribute('data-wtb-cond', String(i)); return {i, text: e.innerText.replace(/\\s+/g, ' ').trim()}; })))()"""


RESULTS_JS = """(() => JSON.stringify([...document.querySelectorAll('a[href*="/w/"]')].map(a => ({href: a.href,
  text: (a.innerText || '').trim()})).filter(x => x.text.length > 3).slice(0, 30)))()"""


def find_offers(br, book: SpikeBook) -> list[Offer]:
    br.pacer.wait(DOMAIN)
    q = book.isbn or f"{re.split(r'[:(]', book.title)[0].strip()} {book.author}"
    br.open(f"https://www.thriftbooks.com/browse/?b.search={quote_plus(q)}")
    br.settle('button[role=radio][class*=conditionOption], a[href*="/w/"]', 10, 1.0)
    ensure_not_blocked(br)
    if not book.isbn and "/w/" not in (br.cdp.get_current_url() or ""):
        hit = next((r["href"] for r in json.loads(br.js(RESULTS_JS)) if title_matches(r["text"], book)), "")
        if not hit:
            return []
        br.pacer.wait(DOMAIN)
        br.open(hit)
        br.settle('button[role=radio][class*=conditionOption]', 10, 1.0)
        ensure_not_blocked(br)
    page = json.loads(br.js(LD_JS))
    url = br.cdp.get_current_url()
    if book.isbn:
        # the ISBN search may land on another edition of the work; switch to this ISBN's own page
        shown = re.search(r"ISBN13:\s*(\d{13})", br.text() or "")
        if shown and shown.group(1) != book.isbn:
            target = ""
            for item in page["ld"]:
                offs = item.get("offers", [])
                for o in offs if isinstance(offs, list) else [offs]:
                    u = o.get("url", "") if isinstance(o, dict) else ""
                    if o.get("gtin13") == book.isbn or (book.isbn10 and f"isbn={book.isbn10}" in u):
                        target = u
                        break
                if target:
                    break
            if not target:
                return []  # this edition isn't sold here
            br.pacer.wait(DOMAIN)
            br.open(target)
            br.settle('button[role=radio][class*=conditionOption]', 10, 1.0)
            page = json.loads(br.js(LD_JS))
            url = br.cdp.get_current_url()
    offers = []
    for item in page["ld"]:
        author = item.get("author", {})
        author = author.get("name", "") if isinstance(author, dict) else ""
        offs = item.get("offers", [])
        for o in offs if isinstance(offs, list) else [offs]:
            if not isinstance(o, dict) or "price" not in o:
                continue
            if book.isbn and o.get("gtin13") and o["gtin13"] != book.isbn:
                continue
            cond = o.get("itemCondition", "").rsplit("/", 1)[-1].replace("Condition", "")
            p = parse_price(f"{o['price']}", o.get("priceCurrency", "USD"))
            if p:
                offers.append(Offer(site=NAME, url=o.get("url") or url, price=p[0], currency=p[1],
                                    condition="Used" if cond == "Used" else cond, title=page["title"] or item.get("name", ""),
                                    author=author, extra={"gtin13": o.get("gtin13", ""), "pinned": bool(book.isbn)}))
    # JSON-LD doesn't always list every condition; the page's condition buttons do ("Acceptable $11.99").
    # They belong to the edition (format) selected for this ISBN.
    page_opts = json.loads(br.js(CONDITIONS_JS))
    title = page["title"]
    ed = {} if book.isbn else page_edition(br.text())
    from_page = []
    for o in page_opts:
        if re.search(r"Unavailable|^New\b", o["text"]):
            continue
        m = re.match(r"([A-Za-z ]+?)\s*\$\s?([\d,.]+)", o["text"])
        if m:
            p = parse_price("$" + m.group(2), "USD")
            if p:
                from_page.append(Offer(site=NAME, url=url, price=p[0], currency=p[1], condition=m.group(1).strip(),
                                       title=title, author=offers[0].author if offers else "",
                                       publisher=ed.get("publisher", ""), year=ed.get("year"),
                                       extra={"cond_idx": o["i"], "pinned": bool(book.isbn),
                                              **({"isbn13": ed["isbn13"]} if ed.get("isbn13") else {})}))
    return from_page or offers


def open_offer(br, offer: Offer) -> None:
    br.pacer.wait(DOMAIN)
    br.open(offer.url)
    br.settle('button[role=radio][class*=conditionOption]', 10, 1.0)
    ensure_not_blocked(br)
    # select the condition option showing this price, so the visible price is the offer's price
    opts = json.loads(br.js(CONDITIONS_JS))
    want = f"{offer.price:.2f}"
    for o in opts:
        if want in o["text"].replace(",", ""):
            br.js("(() => { const e = document.querySelector('[data-wtb-cond=\"%s\"]'); if (e) e.click(); return 1; })()" % o["i"])
            time.sleep(2.5)
            break
    # the selected condition must now be the offer's: its button is checked and the headline shows the price
    ok = br.js("(() => { const b = document.querySelector('button[role=radio][aria-checked=true][class*=conditionOption]');"
               " return b ? b.innerText.replace(/\\s+/g, ' ') : ''; })()") or ""
    if want not in ok.replace(",", ""):
        raise RuntimeError(f"ThriftBooks: could not select the {want} condition (selected: {ok!r})")
