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

## Per-site checklist (filled in during M2)

For each site:

- search URL template (ISBN / keywords) with used filter and price sort;
- result-list parser and item-page price, title, cover and logo selectors;
- cookie-banner button selector;
- CSS hide-list (ads, chat, sticky bars);
- captcha or block signatures;
- what an e-book, Kindle or audio listing looks like, so it can be rejected.
