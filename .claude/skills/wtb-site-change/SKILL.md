---
name: wtb-site-change
description: Change or repair how WhatTheBook searches and screenshots one shop (AbeBooks, Amazon, eBay, World of Books, ThriftBooks) — a changed page layout or selector, a new popup, a block, offers not found, wrong condition or edition accepted, a bad screenshot — or add a new shop. Covers where the code lives, recording fixtures, offline tests, a minimal live check and the visual audit. Use whenever src/whatthebook/sites/ or the offer filtering needs to change.
---

# /wtb-site-change — one shop, safely

Read first: `docs/sites.md` (per-site search URLs, selectors, gotchas), `docs/stages/offers-capture.md`
(offer filtering, screenshot cleaning and checks), and the M2/M4 audit findings in
`docs/milestones-1-2-conclusion.md` and `docs/milestones/m4-offers-capture.md`.

## Code map
- `src/whatthebook/sites/<site>.py` — search URL, result parser, offer → item page, cleaner extras,
  logo selectors, block signatures.
- `src/whatthebook/sites/base.py` — shared: `parse_price`, `is_used`, `title_matches`, `matches_book`,
  `edition_compatible`, `page_edition`, `clean_page`, `highlight_price`, `run_checks`, `SiteBlocked`.
- `src/whatthebook/stages/offers.py`, `capture.py`, `parallel.py` — the loop over books × sites, one
  browser per site in parallel, caching of `SiteAttempt`s.
- `src/whatthebook/browser.py` — SeleniumBase session, pacing, captcha pause, closed-window watchdog.
- `config.toml` `[offers] sites` (priority order) and `[pacing]`.

## Non-negotiables
- Used copies only; no Kindle, e-book, audio; never the buy-box/featured/recommendation price.
- The outlined price in the screenshot must equal the recorded price, on a page of **the same
  edition** (ISBN on page when known). If it can't be proven, return no offer.
- No captcha solving, no proxies, no fingerprint tricks, no faster pacing without the owner's OK.
- Default tests stay offline.

## Procedure
1. **Reproduce from the cache, not the live site.** Raw pages of every attempt are in
   `work/raw/offers/<book_id>/<site>_{search,item,error}.html`. Find a failing and a passing example.
2. **Record a fixture.** Copy the relevant page(s) to `tests/fixtures/` (trim personal data, e.g.
   delivery address/postcode) and write a failing test in `tests/test_sites_offline.py` (or
   `test_offers_offline.py` for filtering) that states the expected offer/none.
3. **Fix** in the site module, keep shared logic in `base.py` only if every site benefits. Run
   `uv run pytest`.
4. **Minimal live check** (tell the owner first; it opens a visible browser): one or two affected books,
   one site — `uv run wtb offers --book <id> --sites <site> --redo`. Watch for captchas.
5. **Look at every new screenshot** (verify skill, Step 3 criteria). Automatic checks passing is not
   enough; M2 found wrong editions that passed them.
6. Only then propose re-running the other affected attempts, with the count and a time estimate
   (≈ 8–15 s per request).
7. **Docs:** update the site row in `docs/sites.md` (what changed, date), and
   `docs/stages/offers-capture.md` if the filtering rules changed.

## Adding a new shop
Copy the shape of the closest existing module, register it where the others are listed (grep for
`"thriftbooks"` in `src/whatthebook/`), add it to `config.toml` `[offers] sites` **only after** the
owner agrees (it changes which 3 prices a book gets). Probe its terms and protection first and record
them in `docs/sites.md`; no accounts without the owner's approval.
