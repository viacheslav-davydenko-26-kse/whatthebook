# M4: offers and capture for all books (2026-11-27)

**Method:** stages 5–6 as one live command (`wtb offers`). The 69 priced books (`auto`, `auto_flagged`, `accepted`) are searched on the sites in priority order (AbeBooks, Amazon, eBay, World of Books, ThriftBooks) until 3 sites have a qualifying used offer. The cheapest qualifying offer is opened, the page is cleaned, the automatic checks run, and a JPEG is saved. Books with an ISBN are searched by that ISBN (edition pinned). The other 17 are searched by title and author, and the publisher and year come from the listing or item page. Free; no paid API; shop pacing unchanged (8–15 s per domain).

## Result
| Measure | Value |
|---|---|
| Books | 69 |
| 3 prices / 2 / 1 / 0 | 44 / 11 / 7 / 7 |
| Prices filled | 161 (USD 149, GBP 9, EUR 3) |
| Site attempts: ok / none / exception / blocked / error | 161 / 108 / 2 / 0 / 0. Every site a book needed has a status in `attempts.csv`. Sites not needed once 3 are ok are `not_needed`; after an exception, the next site is `not_tried` |
| Per site ok | AbeBooks 61/69, Amazon 39/69, eBay 50/69, World of Books 6/34, ThriftBooks 5/30 |
| Captchas | 0 |
| Cover check (cover image on a priced page vs the owner's photo, ≥ 15 ORB inliers) | match 37, no match 25, no cover image 7 (evidence only, not a gate) |
| Every filled price has a screenshot whose automatic checks all passed | yes: 161/161. For books with an ISBN, the ISBN is on the page. Only passing screenshots are in `screens/` |
| Cheapest re-check, 5 random prices (seed 20261127) | none had a cheaper qualifying offer (the re-search uses the same parsers, so this shows the results are repeatable) |

**No offers (7):** 4 Polish Alfa editions (1988–1991), *Romanian Short Stories* (OUP 1971), *Enciclopedia istoriografiei românești* and Grabert's *Deutsche Literaturgeschichte*. Not re-run (owner, 2026-11-27).

## Price exceptions (`output/offers/exceptions.csv`, owner 2026-11-27)
Two captured prices failed the visual audit as wrong editions. They are kept out of the prices, listed with their screenshot (moved to `rejected/`), and never retried (`wtb offers-exception`):
- *The Perfect Wagnerite*, AbeBooks US$ 7.00: Brentano's 1911 copy; the row says Digireads 2012.
- *The Struggle for Mastery in Europe*, eBay GBP 5.00: a later paperback; the row is the certain Clarendon 1954 edition.

Both came from listings that state neither publisher nor year (the stage rule accepts them with "рік у пропозиції не вказано"; 5 other prices carry that note).

## Defects found during M4, all fixed
| Problem | Found by | Fix |
|---|---|---|
| eBay: for sellers abroad the outlined price was the "Approximately US $" conversion | visual audit | record the item's own price and currency (GBP / EUR / PLN …); a price text containing "approx" fails `price_in_view` |
| Amazon: the pinned (featured) offer at the top of the all-offers panel was skipped; it was sometimes the cheapest (e.g. $2.32 vs $24.91) | visual audit | read the pinned offer too; 6 prices got cheaper |
| Amazon: "no used offer" decided from panel text that also shows while offers are loading → a real offer became `none` (*Mann und Frau*) | re-run comparison | decided only from Amazon's own marker `#aod-offer-list.aod-zero-offer-class` |
| eBay: the condition was read from the whole card, so a title containing "New" made used copies "New" (*Old South, New South*, *Gothic Fox*) | owner | condition from the card's condition line, title skipped; both books gained an eBay price |
| eBay: "People who viewed this item also viewed" strips with competing prices | visual audit | hide the strip up to the item boundary, again just before the checks |
| eBay: with 0 results, "recently viewed" cards from earlier books were parsed | report review | parse the results list only |
| eBay: valid listings rejected because the title carried the author or "Opens in a new window" | report review | title matching strips those |
| A closed or crashed browser produced a stream of `error` rows | run | the run (or that site's worker) stops; nothing is cached for it |
| AbeBooks discount pages: the price marker landed on a 1×1 px screen-reader copy ("Current price: US$ 3.38"), so the outline was invisible (*A Coffin for Dimitrios*) | proof sheet (outline found in 160/161) | price elements smaller than 8 px are skipped; that attempt recaptured, same offer |

*Old South, New South* on amazon.co.uk (the owner found it there) is out of scope: the storefront is amazon.com (decisions, 2026-11-26), and amazon.com has only new copies of that ISBN.

## Speed
The sequential mode spent about 106 min in site attempts (eBay 44 min, AbeBooks 22, Amazon 20, World of Books 12, ThriftBooks 9). Changes that keep the logic:
- **One browser per site, in parallel** (`stages/parallel.py`, the default; `--sequential` keeps the old mode). Each site runs in its own process with its own copy of the profile. A site is only started while fewer than 3 earlier sites are ok or still running, so the kept prices are exactly the first 3 ok sites in priority order (tested over every outcome and finishing order). Books are pipelined. Per-domain pacing is unchanged, because each domain is used by only one worker. Expected wall time for a full run: the slowest site's total (eBay, about 45 min) instead of the sum (about 106 min).
- Polling for page content instead of fixed 5–7 s sleeps after every load; Amazon's lazy-load scrolling stops as soon as nothing new loads; the popup-dismiss pass stops when nothing was clicked.
- What remains is mostly the pacing floor: two page loads per attempt at 8–15 s each. Lowering it needs the owner's approval (CLAUDE.md).

## Files
- `output/offers/screens/` (161 passing screenshots), `output/offers/rejected/` (failed checks and the 2 exceptions), `output/offers/unused/` (captures from a 4th/5th site that was not needed); never priced. `output/index.html` links every book to its photo, attempts, screenshots and raw pages
- `output/offers/attempts.csv`, `books.csv`, `exceptions.csv`, `summary.json`; raw search and item HTML in `work/raw/offers/<book_id>/`; the 8 runs compacted into `output/logs/offers.log`

## Open issues carried forward
- Listings that state no edition are still accepted with a note (the 2 exceptions came from these); M5 export shows the note.
- ISBN pinning misses pre-ISBN copies (books from before about 1970, Polish 1980s books): a title-search fallback is a candidate.
- "Cheapest" = cheapest among the offers loaded (eBay first page, Amazon panel up to 3 more pages).
- 6 Amazon `none` results were restored from an earlier run instead of re-run (owner, 2026-11-27). That earlier run used the text heuristic later found to be unreliable.
- *A Coffin for Dimitrios*: pinned to Google's Carroll & Graf ISBN, but the photo shows the Vintage cover. The owner accepted its prices (2026-11-27).
- Lens shop links not used as leads yet.
