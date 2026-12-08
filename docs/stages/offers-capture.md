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
`wtb qa sample` builds a contact sheet of random screenshots in `output/offers/qa/` for a quick human look.

## Fewer than 3 offers
- **1–2 offers:** fill those cells, leave the others empty, and note "пропозицій: N з 3".
- **0 offers on all reachable sites, no site blocked:** the book goes to the `нема пропозицій` sheet.
- **Any site still `blocked`:** the row stays pending and is retried.

## Implementation (M4, `stages/offers.py`)
- **One live command for stages 5 and 6:** `wtb offers` searches a site and captures its offer before moving to the next site, because the capture needs the page the search just opened. `wtb offers-report` rebuilds the reports offline.
- **Cache:** one `SiteAttempt` per book × site under `offers:<site>`. `ok` and `none` are final; `blocked` (captcha not cleared) and `error` (page load failure, Amazon panel not opening, any exception) are retried on the next run and never count as "no offers". A screenshot of every `error`/`blocked` attempt is kept in `output/offers/rejected/`, its page in `work/raw/offers/<book_id>/<site>_error.html`.
- **Edition pinning:** a book with an ISBN is searched by that ISBN on every site (the offers are that edition; `edition_ok` also requires the ISBN on the item page). A book without an ISBN is searched by title + author; listings and item pages are then checked against the book's publisher (and year when certain) using the details the page states (`page_edition`). Volume numbers must agree for one volume of a set, and an AbeBooks listing in another language is rejected.
- **Flagged books (`auto_flagged`):** the ISBN is Google's best guess, so the row keeps the note "видання не підтверджено" until the owner accepts its prices in the proof sheet. A **cover check** gives evidence: the cover image on the screenshotted page is cropped from our own screenshot and matched against the owner's photo (ORB + RANSAC, `stages/cover.py`). Unrelated pairs gave ≤ 8 inliers in calibration and same-cover pairs 15+, so ≥ 15 is reported as "match". It is recorded per attempt (`cover_inliers`) and summarised per book, **not** used as a gate: title-page photos and worn covers match poorly.
- **Slots:** files are `<Title_Slug>-<Site>-<slot>.jpg`; the report renames a file when a retried site changes its final column.
- **Outputs** (for a batch in `batches/<batch>/2-capture/`, for books in no batch in `output/offers/`): `screens/` (exactly the priced screenshots), `rejected/` (failed checks, errors, audit exceptions; never priced), `unused/` (ok captures from a 4th/5th site not needed; never priced), raw pages `work/raw/offers/<book_id>/<site>_{search,item}.html` (shared cache), log `logs/offers.log` (appended per run), `index.html` (every book linked to its photo, attempts, screenshots and raw pages), `attempts.csv` (every book × site, incl. `not_needed` once 3 sites are ok), `books.csv` (per book: outcome `priced` / `priced_partial` / `no_offers` / `pending_retry`, prices, cover summary, Ukrainian notes), `summary.json`.
- `wtb qa sample [--n 24] [--seed N]` writes contact sheets to `output/offers/qa/` (with `--batch B`: `batches/B/2-capture/qa/`).
- **Parallel mode (default):** one browser per site, each in its own process with its own profile copy (`.browser-profile-<site>`, made once from `.browser-profile` without caches). A site starts for a book only while fewer than 3 earlier sites are ok or running, so the kept prices equal the sequential order. A site's browser starts when a book first needs it, also mid-run: a `none` on an early site makes the book need the next one (before 2026-11-28 only the sites needed at the start got a browser, so such books stayed partial until a rerun; `test-100a`: 17 partial books after the first run). `--sequential` runs one browser. A crashed worker stops only its site; its books stay pending.
- **Price exceptions:** `wtb offers-exception <book_id> <site> --reason …` rejects a captured price after the visual audit (status `exception`); listed in `output/offers/exceptions.csv`.
- **Proof sheet (`wtb proof build`, before M5):** checks every priced screenshot without trusting the capture code. The red outline is found in the image pixels; local OCR (RapidOCR) reads the price inside it, which must equal the cell value; OCR of the page area around it must contain ≥ 60% of the main title's words; the file must be the attempt's own, named `<book slug>-<Site>-<price column>`. Results are cached per file hash under the `proof` stage. `output/offers/proof.xlsx` has `Підсумок`, `Каталог (демо)` (the M5 table with local links; after saving, the workbook is read back and every link is followed to its screenshot) and `Перевірка цін` (one row per price: owner's photo, page crop, price crop, checks, a `Ваш висновок` dropdown). `wtb proof import` caches every verdict (`verdict:<site>`, tied to the offer's price and URL): "✓ …" (or a lone "так", "ok", "accept", "yes", "+") accepts the price; "✗ …" (or a first word "x", "ні", "no", "reject", "-") makes it an exception; any other text stops the import with nothing recorded, so a "no" in free text can never count as acceptance (`models.verdict_kind`). A book whose prices in use are all accepted is **edition-confirmed by the owner**: the note "видання не підтверджено" goes (`edition_confirmed` in `books.csv`, a chip in `index.html`). A changed offer needs a new verdict. Rebuilding the sheet keeps the verdicts.
- **eBay:** the condition comes from the card's condition line, never from the title; sellers abroad are recorded in their own currency (not the "Approximately US $" line); "also viewed" strips are hidden.
- **Amazon:** the pinned (featured) offer is read along with the list; "no used offer" only when Amazon marks the loaded list as empty (`aod-zero-offer-class`).
