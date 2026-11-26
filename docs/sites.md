# Sites

The status of each site as of the 2026-11-26 probe, using a plain HTTP GET with a desktop browser User-Agent. Selectors and search URLs are filled in during M2 and kept in `src/whatthebook/sites/<site>.py`. This file records the findings.

| Site | Storefront | Currency | Plain HTTP | Protection seen | Notes |
|---|---|---|---|---|---|
| AbeBooks | abebooks.com | USD | 200 | CloudFront | Search supports a used filter and price sort; item pages show the cover. An official search API exists but needs affiliate approval and bans scraping. |
| Amazon | amazon.com | USD | 200 | CloudFront | Used offers sit in the "All buying options" (AOD) panel. Exclude the Kindle format. Conditions of Use forbid robots. PA-API 5 retired in 2026; its successor (Creators API) needs an Associates account. |
| eBay | ebay.com | USD | **403** | Akamai Bot Manager | Needs a real browser. Search filter: used condition, Books category, sort by lowest price. The Browse API (free developer account) could cross-check prices later. |
| World of Books | worldofbooks.com (en-gb) | GBP | 301 → | Cloudflare | `wob.com` redirects to `worldofbooks.com`. Product pages list prices per condition. |
| ThriftBooks | thriftbooks.com | USD | **406** | unknown WAF | Needs a real browser. Work pages list editions with used prices. |

Requests in the probe left through EU edge nodes (PRG, VIE, WAW), so sites may localise prices or show "doesn't ship to" notices. The storefront and currency are pinned in `config.toml`; a page shown in a different currency fails the `price_matches` check.

## Browser probe (2026-11-26, ISBN 9780195126716, real Chromium)
| Site | Loads in browser | Ship-to detected | Popups to clear | Notes |
|---|---|---|---|---|
| AbeBooks | yes | Ukraine (USD) | — | search by ISBN works |
| Amazon | yes | Ukraine | — | product page `/dp/<ISBN-10>` |
| eBay | yes (no Akamai block) | UKR 01001 | Google sign-in overlay, large ad | 0 used results that ship to Ukraine for this ISBN |
| World of Books | yes | — (GBP) | cookie banner | search found the book (£45.99) |
| ThriftBooks | yes | — | cookie banner | ISBN search redirects straight to the item page |

### Availability with ship-to Ukraine (2026-11-26)
| Book (ISBN) | AbeBooks used: total / ship to UA | eBay used results (ship to UA) | Amazon AOD used |
|---|---|---|---|
| Davis, Problem of Slavery… Revolution (9780195126716) | 9 / 0 | 0 | Used–Very Good $24.95 + $60.44 delivery |
| Schroeder, The Snowball (9780553805093) | 30 / 0 | 0 | not probed |
| Hanley, Our Great Purpose (9780691179445) | 16 / 0 | 0 | not probed |

Useful structure found: AbeBooks `data-test-id` hooks (`listing-title-link`, `listing-price`, `listing-condition`); a "doesn't ship to <country>" note per listing. Amazon AOD panel: `/dp/<ISBN-10>?aod=1&condition=used`, sorted by price + delivery. ThriftBooks: JSON-LD `offers` with `itemCondition`, `price`, `gtin13`. World of Books: product cards carry `data-ean` and `data-product-url`. SeleniumBase `cdp.evaluate` needs IIFE-wrapped scripts.

## Implementation notes (M2, see src/whatthebook/sites/)
| Site | Search | Offer data | Screenshot page | Gotchas |
|---|---|---|---|---|
| AbeBooks | `SearchResults?isbn=…&sortby=17&n=100121503` (used, lowest price) | `data-test-id` listing hooks; "doesn't ship to <country>" note per listing | item page (BookDetailsPL) | — |
| Amazon | `/dp/<ISBN-10>?aod=1&condition=used` | all-offers panel `#aod-offer`; price from `.a-offscreen`, else whole + fraction | product page with the panel open, offer scrolled into view | panel may not open (click `#aod-ingress-link`; never use the buy box); address popover "Dismiss"; never click "Close" |
| eBay | plain `/sch/i.html?_nkw=<ISBN>&_sop=15` (category/condition URL filters returned 0) | `li.s-card`; condition read from card text; skip below "Results matching fewer words" | item page `/itm/` | hide "People who viewed…/Similar items" by heading (a generic carousel rule hid the cover) |
| World of Books | `/en-gb/search?q=<ISBN>` | cards with `data-ean`, `data-product-url`; product page shows one condition | product page | often new-only or no results; cookie banner "Reject All"; sticky Shopify header |
| ThriftBooks | `/browse/?b.search=<ISBN>` (redirects to item) | condition buttons `button[role=radio][class*=conditionOption]` (JSON-LD misses conditions) | item page with the condition selected and verified | redirect may land on **another edition**; ISBN-on-page check; switch via offer URL (unreliable) |

SeleniumBase `cdp.evaluate` strips `return ` from the last line of a script; use `Browser.js()` (adds a trailing `;` line).

## Per-site checklist (original plan)

For each site:

- search URL template (ISBN / keywords) with used filter and price sort;
- result-list parser and item-page price, title, cover and logo selectors;
- cookie-banner button selector;
- CSS hide-list (ads, chat, sticky bars);
- captcha or block signatures;
- what an e-book, Kindle or audio listing looks like, so it can be rejected.

## M4 additions (search without an ISBN, see src/whatthebook/sites/)
| Site | Title + author search (book has no ISBN) | Edition details used |
|---|---|---|
| AbeBooks | `SearchResults?tn=<main title>&an=<author>&sortby=17&n=<used>` | listing: "Published by X, YEAR", "Language:", ISBN; listings in another language are rejected |
| Amazon | `/s?k=<title author>&i=stripbooks` → first 2 matching print editions (ISBN-10 ASINs from the Hardcover/Paperback links) → `/dp/<asin>?aod=1&condition=used` | product details "Publisher : X (date)"; an open panel with no used offers, or a page with no used-offer link at all, is `none` |
| eBay | `_nkw=<main title> <surname>&_sop=15` | item specifics on the item page (Publisher) |
| World of Books | `/en-gb/search?q=<title author>` → cards whose text names the author; with an ISBN only cards whose `data-ean` equals it | product page "Publisher … Year published …", "ISBN 13" |
| ThriftBooks | `/browse/?b.search=<title author>` → first `/w/` link whose text matches the title | "Publisher:", "ISBN13:" of the shown edition |
