# Offers and capture stages (5–6)

## 5 offers
For each book with status `auto`, `auto_flagged` or `accepted`, visit the sites in priority order (`config.toml`; default AbeBooks, Amazon, eBay, World of Books, ThriftBooks) until 3 sites have a qualifying offer, or all 5 have been tried.

Per site:

1. **Search.** Use the ISBN when the chosen edition has one, otherwise author + title (+ publisher). Use the site's own used-condition filter and price-ascending sort where it has them (details per site in [../sites.md](../sites.md)).
2. **Parse** the result list into raw offers.
3. **Reject** any offer that is:
   - new (not used);
   - Kindle, e-book, audiobook, or "print on demand" (when it is marked as such);
   - an obviously different language or translation;
   - by a different author;
   - with a title `token_set_ratio < 85`.
4. **Edition compatibility.**
   - **Publisher:** if the book's publisher is known and the listing states one, they must match (aliases allowed: "OUP" = "Oxford University Press" = "Clarendon Press").
   - **Year:** if the book's year is certain and the listing states a year, the two must be within ±1, or the listing must be marked as a reprint of that edition.
   - **Missing information:** a listing that states neither is acceptable but gets the note "рік у пропозиції не вказано".
   - **Sets:** for sets, the listing must describe the set (volume count), not a single volume.
5. **Keep** the cheapest passing offer by item price. Shipping is ignored. The currency is the storefront's native one.

**Outcomes per site:** `ok` (an offer was kept), `none` (searched, nothing qualified) or `blocked` (could not search). `blocked` is retried in later runs and never counts as "no offers".

## 6 capture
For each kept offer:

1. Open the **item page**, not the search page: it shows site, title, cover and price together.
2. Dismiss the cookie banner using the site's accept or reject button selector.
3. Inject CSS that hides known ad slots, iframes, chat widgets, sign-in nags and sticky promo bars (per-site lists plus generic rules).
4. Scroll so that the site logo, title, cover and price are inside the viewport. The window is 1440×1000; a taller viewport is allowed via CDP when the page needs it.
5. Take a viewport screenshot and save it as JPEG q85: `<Title_Slug>-<Site>-<slot>.jpg`.
   - `Title_Slug`: ASCII-folded title words joined by `_`, max 60 chars.
   - `slot`: price column 1–3.
   - If two books share a slug, add `_2`.

### Checks (all must pass)

| Check | How |
|---|---|
| `price_matches` | price element's bounding box is in the viewport and its parsed text equals `Offer.price` and currency |
| `title_in_view` | title element is in the viewport and fuzzy-matches the book title (≥ 85) |
| `logo_in_view` | site logo element is in the viewport |
| `no_overlay` | no visible `fixed`/`sticky` element above the content covering > 10% of the viewport |
| `no_captcha` | none of the site's block signatures are present |
| `edition_ok` | offer passed the compatibility check in stage 5 |

- **On failure:** re-clean and retry once. If it still fails, the offer is marked `capture_failed`. The next-cheapest passing offer on that site is tried once; after that the site counts as `none` for this book.
- **The visible price is the source of truth.** `Screenshot.visible_price` is read from the DOM at capture time and is what export writes, so the cell always equals the screenshot.

### QA
`wtb qa sample` builds a contact sheet of random screenshots in `output/qa/` for a quick human look.

## Fewer than 3 offers
- **1–2 offers:** fill those cells, leave the others empty, and note "пропозицій: N з 3".
- **0 offers on all reachable sites, no site blocked:** the book goes to the `нема пропозицій` sheet.
- **Any site still `blocked`:** the row stays pending and is retried.
