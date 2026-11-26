"""Shared site machinery: offer model, price parsing, page cleaning and screenshot checks.

Every site module provides: NAME, BRAND (for the logo check), HOME, find_offers(br, book) and
open_offer(br, offer). Cleaning and checks here are generic and read the rendered page."""

from __future__ import annotations

import json
import re
import time
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field

from ..textutil import author_match, fold, title_sim

# ---------------------------------------------------------------- models


class SpikeBook(BaseModel):
    key: str
    title: str
    author: str
    isbn: str = ""  # ISBN-13
    isbn10: str = ""
    publisher: str = ""
    year: int | None = None


class Offer(BaseModel):
    site: str
    url: str
    price: Decimal
    currency: str
    condition: str = ""
    title: str = ""
    author: str = ""
    publisher: str = ""
    year: int | None = None
    format: str = ""
    ships_note: str = ""  # e.g. "doesn't ship to Ukraine" (recorded, not filtered: owner chose to ignore shipping)
    extra: dict = Field(default_factory=dict)


class Checks(BaseModel):
    price_in_view: bool = False
    title_in_view: bool = False
    logo_in_view: bool = False
    no_overlay: bool = False
    no_captcha: bool = False
    edition_ok: bool = True  # the book's ISBN appears on the page (when the ISBN is known)
    overlays: list[str] = Field(default_factory=list)
    price_text: str = ""

    @property
    def ok(self) -> bool:
        return all((self.price_in_view, self.title_in_view, self.logo_in_view, self.no_overlay, self.no_captcha,
                    self.edition_ok))


# ---------------------------------------------------------------- prices

CURRENCY = [("US$", "USD"), ("USD", "USD"), ("$", "USD"), ("£", "GBP"), ("GBP", "GBP"), ("€", "EUR"),
            ("EUR", "EUR"), ("₴", "UAH"), ("UAH", "UAH"), ("грн", "UAH")]


def parse_price(text: str, default_currency: str = "") -> tuple[Decimal, str] | None:
    """'US$ 7.98' -> (7.98, 'USD'); '£45.99' -> (45.99, 'GBP'); '$24\\n95' (Amazon split) -> 24.95."""
    if not text:
        return None
    t = text.replace(" ", " ").strip()
    cur = next((code for sym, code in CURRENCY if sym in t), default_currency)
    m = re.search(r"(\d{1,3}(?:[,\s]\d{3})*|\d+)(?:[.,](\d{2}))?", t)
    if not m:
        return None
    whole = re.sub(r"[,\s]", "", m.group(1))
    frac = m.group(2)
    if frac is None:  # Amazon renders "$24" + "95" as separate lines
        m2 = re.match(r"\s*\n\s*(\d{2})\b", t[m.end():])
        frac = m2.group(1) if m2 else "00"
    try:
        return Decimal(f"{whole}.{frac}"), cur
    except InvalidOperation:
        return None


def is_used(condition: str) -> bool:
    c = condition.lower()
    return any(w in c for w in ("used", "pre-owned", "very good", "good", "acceptable", "like new", "fair",
                                "well read", "poor")) and c.strip() not in ("new", "brand new")


EBOOK_RE = re.compile(r"\b(kindle|e-?book|audiobook|audio cd|audible|mp3|digital|pdf|epub)\b", re.I)


def title_matches(offer_title: str, book: SpikeBook) -> bool:
    """Listing titles are often truncated ("... Age o...") or carry the author ("The Snowball by Alice
    Schroeder") or omit the subtitle; compare against the full and the main title."""
    from rapidfuzz import fuzz
    t = re.sub(r"\s+(?:by|von)\s+.*$", "", offer_title.replace("\n", " "), flags=re.I)
    t = re.sub(r"\s+[-–]\s+[^-–]*\b" + re.escape(book.author.split()[-1]) + r"\b.*$", "", t, flags=re.I)
    truncated = bool(re.search(r"(\.\.\.|…)\s*$|(\.\.\.|…)\s*[,-]", t))
    t = re.sub(r"(\.\.\.|…).*$", "", t).strip(" ,:-")
    main = re.split(r":", book.title)[0]
    if title_sim(t, book.title) >= 85 or title_sim(t, main) >= 90 and len(fold(t).split()) <= len(fold(main).split()) + 1:
        return True
    if truncated and len(fold(t)) >= 12:  # a truncated listing title must be a prefix of the book title
        return fuzz.partial_ratio(fold(t), fold(book.title)) >= 92 and fold(book.title).startswith(fold(t)[:10])
    return False


def matches_book(offer: Offer, book: SpikeBook) -> tuple[bool, str]:
    if EBOOK_RE.search(f"{offer.format} {offer.title}"):
        return False, "e-book/audio"
    if not is_used(offer.condition):
        return False, f"not used ({offer.condition})"
    if offer.title and not title_matches(offer.title, book):
        return False, f"title mismatch ({offer.title[:60]})"
    if offer.author and book.author and not author_match(offer.author, book.author) \
            and fold(book.author).split()[-1] not in fold(offer.author + " " + offer.title):
        return False, f"author mismatch ({offer.author})"
    return True, ""


# ---------------------------------------------------------------- page cleaning

# Not "Close": it also closes content panels we screenshot (Amazon's all-offers panel, seen in M2).
REJECT_TEXTS = ["Reject All", "Reject all", "Reject", "Decline", "Decline all", "Necessary only",
                "Only necessary", "Dismiss", "No thanks"]
ACCEPT_TEXTS = ["Accept All Cookies", "Accept all", "Accept All", "Accept", "Got it", "OK"]
HIDE_CSS = """
iframe:not([title*="captcha" i]):not([src*="captcha"]), [id^="google_ads"], [id*="div-gpt-ad"],
[class*="adslot" i], [data-ad], [aria-label="Advertisement"], #credential_picker_container,
#credential_picker_iframe, [class*="chat-widget" i], #onetrust-banner-sdk, .onetrust-pc-dark-filter,
[class*="cookie-banner" i], [id*="cookie-banner" i], [class*="newsletter-popup" i]
{ display: none !important; visibility: hidden !important; }
"""


def click_by_text(br, texts: list[str]) -> str:
    """Click the first visible control whose label equals one of `texts`. Labels often sit in an inner
    <span> (Amazon's a-button), so the nearest clickable ancestor is clicked."""
    js = """(() => { const wanted = %s;
      const els = [...document.querySelectorAll('button, a, [role=button], input[type=button], input[type=submit], span, div')];
      for (const w of wanted) { for (const e of els) {
        if (e.children.length > 2) continue;
        const t = (e.innerText || e.value || '').trim();
        const r = e.getBoundingClientRect();
        if (t === w && r.width > 0 && r.height > 0) {
          const target = e.closest('button, a, [role=button], .a-button, input') || e;
          const inner = target.querySelector && target.querySelector('input');
          (inner || target).click(); return w; } } }
      return ''; })()""" % json.dumps(texts)
    try:
        return br.js(js) or ""
    except Exception:
        return ""


def clean_page(br, extra_css: str = "", extra_clicks: list[str] | None = None) -> list[str]:
    done = []
    for _ in range(2):
        hit = click_by_text(br, (extra_clicks or []) + REJECT_TEXTS)
        if not hit:
            hit = click_by_text(br, ACCEPT_TEXTS)
        if hit:
            done.append(hit)
            time.sleep(1.2)
    css = json.dumps(HIDE_CSS + extra_css)
    br.js("(() => { const s=document.createElement('style'); s.id='wtb-clean'; s.textContent=%s;"
                    " document.head.appendChild(s); return 1; })()" % css)
    br.js("(() => { window.scrollTo(0, 0); return 1; })()")
    time.sleep(0.8)
    return done


# ---------------------------------------------------------------- checks

CHECK_JS = r"""(() => {
  const ARGS = %s;
  const vw = innerWidth, vh = innerHeight;
  const inView = r => r.width > 0 && r.height > 0 && r.top >= 0 && r.left >= 0 && r.bottom <= vh + 1 && r.right <= vw + 1;
  const visible = e => { const s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0.1; };
  const res = {price: '', texts: [], logo: false, overlays: []};
  // price: small element whose digits equal the price digits and that shows a currency marker
  const all = [...document.querySelectorAll('body *')];
  for (const e of all) {
    if (e.children.length > 6) continue;
    const t = (e.innerText || '').trim();
    if (!t || t.length > 40) continue;
    const digits = t.replace(/\D/g, '');
    if (digits !== ARGS.digits) continue;
    if (!/[$£€₴]|US\$|USD|GBP|EUR/.test(t + ' ' + ((e.parentElement && e.parentElement.innerText) || '').slice(0, 60))) continue;
    const r = e.getBoundingClientRect();
    if (inView(r) && visible(e)) { res.price = t.replace(/\s+/g, ' '); e.setAttribute('data-wtb-price', '1'); break; }
  }
  // visible text blocks in the viewport (for the title check, done in Python)
  for (const e of document.querySelectorAll('h1, h2, h3, [itemprop=name], [id*=itle], [class*=itle], a, span, div')) {
    if (e.children.length > 3) continue;
    const t = (e.innerText || '').trim();
    if (t.length < 4 || t.length > 300) continue;
    if (inView(e.getBoundingClientRect()) && visible(e)) res.texts.push(t);
    if (res.texts.length > 400) break;
  }
  // logo: element in view whose alt / aria-label / title / short text names the brand
  const brand = ARGS.brand.toLowerCase();
  for (const e of document.querySelectorAll('img, svg, a, span, div, [aria-label]')) {
    const label = ((e.getAttribute('alt') || '') + ' ' + (e.getAttribute('aria-label') || '') + ' ' +
                   (e.getAttribute('title') || '') + ' ' + (e.children.length === 0 ? (e.innerText || '') : '')).toLowerCase();
    if (label.includes(brand) && inView(e.getBoundingClientRect()) && visible(e)) { res.logo = true; break; }
  }
  for (const sel of ARGS.logo_selectors) {
    const e = document.querySelector(sel); if (e && inView(e.getBoundingClientRect()) && visible(e)) res.logo = true;
  }
  // overlays: fixed/sticky elements covering > 10%% of the viewport that are not allowed
  for (const e of all) {
    const s = getComputedStyle(e);
    if ((s.position !== 'fixed' && s.position !== 'sticky') || !visible(e)) continue;
    const r = e.getBoundingClientRect();
    const area = Math.max(0, Math.min(r.right, vw) - Math.max(r.left, 0)) * Math.max(0, Math.min(r.bottom, vh) - Math.max(r.top, 0));
    if (area < 0.10 * vw * vh) continue;
    if (ARGS.allow.some(a => e.matches(a) || e.closest(a))) continue;
    if (r.top <= 0.15 * vh && r.height < 0.25 * vh && (e.querySelector('a[href="/"], a[href$=".com/"], a[href*="/en-gb"], img, svg'))) continue;  // site header bar
    res.overlays.push((e.tagName + '#' + e.id + '.' + (e.className || '').toString().slice(0, 40)).slice(0, 80));
  }
  // any visible dialog / popover / modal in view counts, whatever its size (e.g. Amazon's address popover)
  for (const e of document.querySelectorAll('[role=dialog], [aria-modal=true], [class*=popover], [class*=modal], [id*=popover], [class*=toast]')) {
    if (!visible(e) || ARGS.allow.some(a => e.matches(a) || e.closest(a))) continue;
    // only elements that float over the page count (eBay labels its in-page buy box role=dialog)
    let floating = false;
    for (let a = e; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if ((cs.position === 'fixed' || cs.position === 'absolute') && (parseInt(cs.zIndex) || 0) > 0) { floating = true; break; }
    }
    if (!floating) continue;
    const r = e.getBoundingClientRect();
    if (r.width < 120 || r.height < 40 || r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw) continue;
    if ((e.innerText || '').trim().length < 10) continue;
    res.overlays.push(('dialog ' + e.tagName + '#' + e.id + '.' + (e.className || '').toString().slice(0, 40)).slice(0, 80));
  }
  return JSON.stringify(res);
})()"""


def highlight_price(br) -> None:
    """Outline the checked price so a reviewer sees at once which price the cell links to.
    Annotation only: nothing on the page is changed or hidden."""
    br.js("(() => { const e = document.querySelector('[data-wtb-price]'); if (!e) return 0;"
          " e.style.outline = '3px solid #d00'; e.style.outlineOffset = '3px'; return 1; })()")


def run_checks(br, offer: Offer, book: SpikeBook, brand: str, logo_selectors: list[str],
               allow_overlays: list[str]) -> Checks:
    digits = f"{offer.price:.2f}".replace(".", "").lstrip("0") or "0"
    args = {"digits": digits, "brand": brand, "logo_selectors": logo_selectors, "allow": allow_overlays}
    raw = json.loads(br.js(CHECK_JS % json.dumps(args)))
    title_ok = any((title_sim(t, book.title) >= 85 and len(fold(t)) >= len(fold(book.title)) * 0.5)
                   or title_matches(t, book) for t in raw["texts"])
    edition_ok = True
    if book.isbn:  # same work but another edition (seen on ThriftBooks in M2) must fail
        page = re.sub(r"[\s-]", "", (br.js("(() => document.body.innerText + ' ' + location.href)()") or ""))
        edition_ok = book.isbn in page or bool(book.isbn10 and book.isbn10 in page)
    return Checks(price_in_view=bool(raw["price"]), price_text=raw["price"], title_in_view=title_ok,
                  logo_in_view=raw["logo"], no_overlay=not raw["overlays"], overlays=raw["overlays"],
                  no_captcha=not br.is_blocked(), edition_ok=edition_ok)
