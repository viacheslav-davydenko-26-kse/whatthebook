# Decisions

## Owner's answers (2026-11-26)

| Topic | Decision |
|---|---|
| Identification method | Google Lens in a free automated browser, "the way it's done by hand". **Avoid paid APIs as much as possible; manual work is free.** A Claude adapter exists but is off; it is enabled only with a key and explicit approval. |
| Accounts | None yet: no Anthropic key, no Google Cloud project, no eBay or Amazon developer accounts. |
| Captchas | The run pauses for the owner to solve them by hand. No automated solvers. |
| The 3 price columns | Cheapest qualifying used offer on **3 different sites**. Sites are tried in priority order. |
| Uncertain edition or year | Best-match edition (same work, language, publisher evidence). An unconfirmed year is written `1962?` with a note. No edition evidence at all → review. A different language or translation is always a different book. |
| Currency / storefront / shipping | Native currency as shown on the page; shipping excluded. Fixed storefronts: abebooks.com, amazon.com, ebay.com, worldofbooks.com (GBP), thriftbooks.com. ~~Average in USD at the ECB rate of the day~~: the average is not computed (2026-11-27, see M4 decisions). |
| Bare number without currency | Means UAH (e.g. reference workbook cell F19 = 816). |
| Multi-volume sets | One row per set; quantity = number of copies of the set; prices for the whole set; missing volumes noted; stray volumes get their own row. |
| Workbook | New workbook in the reference layout (Ukrainian headers, columns A–H), numbers rather than text for prices, average column left empty (2026-11-27), extra sheets `перевірка` and `meta`. Not appended to the reference workbook. |
| Google Drive | OAuth as the owner. Screenshots go into a folder **shared with the owner** (2026-11-27; ID in `.env`), not a folder the app creates; it is someone else's My Drive and the owner has full edit rights; every uploaded file gets "anyone with the link can view" (owner, 2026-11-27). The owner's organisation has Google Cloud turned off, so there is no own OAuth client: upload through rclone (full `drive` scope), with Apps Script or a personal account as fallbacks (see stages/upload-export.md). Ask before the first upload and before any sharing change. Approved 2026-11-27: "test file, then all 161"; screenshots are in a subfolder the app created inside the shared folder (`WhatTheBook screenshots 2026-11-27`). |
| Manual review budget | Up to ~15 items per 75 photos. |
| Scale | Hundreds of photos, no hard deadline. |
| Environment | Linux, Chromium, uv, Python 3.13 via uv (3.14 if all deps support it). No GPU, no Tesseract. |

## M1 decisions (2026-11-26)

| Topic | Decision |
|---|---|
| Text with the image search | Owner's idea (from plan.md): type a query into Lens "Add to your search". Tested in Ukrainian and English; both raised AI Overview coverage 9/12 → 12/12 and publisher accuracy 7/9 → 8/9. **English chosen**: same accuracy, and Google doesn't translate titles. |
| Claim extraction | Free rules parser (rules-v2) over the AI Overview and match titles, checked against Open Library. Google AI Mode is unreliable (throttled after one answer). Haiku adapter kept but off (owner: stay free). |
| Shop links from Lens | Lens gives listing links on ≥3 target sites for 10/12 photos (never World of Books). They are used as **leads** for the offers stage and must pass the same edition, condition, format and storefront checks; otherwise the site is searched directly. |
| Google Books | The keyless quota is shared and exhausted; it needs a free API key (Google Cloud project). Open Library alone is used until then. |
| Delivery location (ship-to) | First "Ukraine as detected" (2026-11-26). After the probe (AbeBooks 0/55 used listings ship to UA; eBay 0 results for 3 books), the owner chose **"ignore shipping"**: the browser keeps the detected location, and the cheapest used offer counts whether or not it ships to Ukraine. Shipping cost is never included. A screenshot may show the site's "doesn't ship to Ukraine" note; that's accepted. Per site: eBay hides non-shipping items, so its search is widened to worldwide item location; Amazon only lists offers that ship to the current address (accepted subset). |
| M2 pass bar | Approved as proposed (2026-11-26). |
| gt07 label | Owner unsure whether #48 is FSG 1983 or Aventura 1984; publisher and year are not scored. |

## M3 review decisions (2026-11-26)

| Topic | Decision |
|---|---|
| Exceptions | Books the owner can't settle from the photos are **exceptions**: kept out of pricing and stored for research by hand or for more photos later. Status `exception`, review action `exception`; listed in `output/identify/exceptions.csv` and, at export (M5), on their own sheet `винятки`. |
| M3 review queue | Jameson vol. 2: accept. Carsten: accept, after "better research": the owner confirmed that ISBN 9780520020849 (University of California Press 1972) is right and asked for the pipeline to find it, not for a hand override. Bucknell Review 1970 (journal issue), Hoffmann *Werke* (set), Heine *Sämtliche Werke* (set) and the stray Mörike volume: exceptions. |
| Review actions | Only `accept`, `override`, `reject`, `add` and `exception` are read; free text in `action` is an error (the owner's free-text answers were mapped after asking, with the original words kept in `note`). |

## M4 decisions (2026-11-27)

| Topic | Decision |
|---|---|
| Wrong-edition prices found by the visual audit | Moved to **price exceptions** (`wtb offers-exception`, `output/offers/exceptions.csv`): not priced, not retried, screenshot kept for the record. 2 in M4. |
| Re-runs | Books with no price are not re-run for M4; the milestone closes with what was found. |
| amazon.co.uk | Out of scope: the Amazon storefront stays amazon.com (2026-11-26). |
| Speed | Each site runs in its own browser in parallel; per-domain pacing unchanged. Lowering the pacing itself is pending the owner's approval. |
| Edition note and year "?" | The owner checked every price in `proof.xlsx` (photo next to the shop page). A book whose prices are all accepted there is edition-confirmed and loses "видання не підтверджено"; "пропозицій: N з 3" and "рік у пропозиції не вказано" stay. The catalogue year is a plain number; "?" stays only in internal reports. |
| Average price (column H) | Not computed by the program: no exchange rates. The header stays, cells are empty; a `валюта` column lists the currencies of E–G so people can average by hand. |

## M7–M9 decisions (2026-11-27): batches, gates, report, publish

| Topic | Decision |
|---|---|
| Inbox | One folder of photos per batch: `inbox/<batch>/`; the batch name is the folder name. The M3 photos are batch `m3-75` (copied in with `wtb batch adopt`; the cache is keyed by file bytes, so nothing is re-run) |
| Gate 2.1 | The gate sheet lists **every** book. Rows the program is sure about come pre-filled `accept`; uncertain rows have an empty action; the owner's earlier decisions come back as made. Price search refuses to run until every row has an action and the owner confirms. An `accept` on an `auto_flagged` row is a confirmation only: the status and the note "видання не підтверджено" stay until the proof sheet confirms the edition |
| Gate 2.2 | The proof sheet (`proof-<batch>.xlsx`) is the final confirmation: every price needs a verdict, then the owner confirms |
| Report folder | `reports/<batch>_<YYYY-MM-DD>/` plus a `.zip`; self-contained, relative links only |
| Workbooks | `table.xlsx` (local links) and `table-online.xlsx` (Drive links) in the report folder replace `output/catalogue.xlsx`; the M5 catalogue stays as a record |
| Drive scope | Only the screenshots and `table-online.xlsx` go to Drive; photos and `index.html` stay in the local folder and the zip. The workbook upload asks every time |
| Batch folder (owner, 2026-12-08) | One folder per batch, `batches/<batch>/`, holds everything of that batch in the order of the flow: `photos/`, `1-identify/` (gate 2.1 sheet), `2-capture/` (proof sheet, screenshots), `3-report/`, `logs/`, `index.html`, `README.md`. Replaces `inbox/<batch>/`, `work/batches/<batch>/`, `output/offers/proof-<batch>.xlsx` + the shared `output/offers/screens/`, and `reports/`. The owner asked because a batch's files were spread over those places. `work/` stays the shared cache. Existing batches move with `wtb batch migrate` |
| Photos of books with no screenshot (owner, 2026-12-08) | The table listed exceptions and books without offers by title only, so the owner could not tell which photo to check by hand. The report folder now copies the photos of every book with no screenshot (no offers, exceptions, unpriced rows to check) into `exception_photos/B###_P###.jpg`, column K of that row links to the first one, and `wtb publish` uploads that folder next to `screenshots/` so `table-online.xlsx` links them on Drive too |
| Online workbook (M9, as built) | Drive name `<report name>_table-online.xlsx` in the screenshots folder (one folder serves every batch, so the name says which report). Its sharing is left as the folder gives it; only screenshots are shared by link. `table-online.xlsx` is also kept in the report folder, listed in `manifest.json`, and the zip is rebuilt to include it. First upload approved by the owner 2026-11-27 |
| Online layout (owner, 2026-11-27, after M9) | **One Drive folder per batch** in the root of the shared folder: `BATCH_DATE/screenshots/B###/` (uploaded fresh for the batch, shared by link) and `BATCH_DATE/table-online.xlsx` linking to them. Replaces the M9 layout; `test-11-27-75` re-published in it as a test (2026-11-27). `wtb publish` asks before every run that uploads or shares (no cached consent); the M5 `wtb upload` folder stays for `output/catalogue.xlsx`. Folder name = the report name `<batch>_<YYYY-MM-DD>` (owner's example) |
| Screenshot layout (owner, 2026-11-28) | **One flat `screenshots/` folder**, in the report and on Drive, each file named `B###_<Title>-<Site>-<n>.jpg`. Replaces the per-book `screenshots/B###/` folders of M8/M9; reports and Drive folders already made keep the old layout until rebuilt |
| Online sharing (owner, 2026-11-27) | **Share the batch's Drive folder by link** in one call instead of each screenshot (161 per-file calls took over an hour). Everything in the folder, `table-online.xlsx` included, opens for anyone with a link. Fallback `[publish] share = "files"` if a Drive policy forbids folder sharing |

## Alternatives considered

| Option | Verdict | Why |
|---|---|---|
| **Google Lens in automated browser** | **Chosen** (owner's call) | Free; good at finding the work from a cover; Lens also OCRs text, including rotated text. Weak on edition and year. Google ToS §5(b) bans automated queries, and SearchGuard detects bots since Jan 2025 [1][2]. Expect captchas, solved by hand. |
| Vision LLM (Claude Opus 5.5) | Optional adapter, off | Best at reading title pages, spines and non-English text. About $0.02 per photo (≤ 4,784 image tokens at $4/M) [3]. Rejected as the default because the owner wants no paid APIs. Revisit if M1 fails its bar. |
| Open Library / Google Books | **Used** for candidates | Free, allowed, give editions, years and ISBNs [4][5]. Patchy for East-European and old books. |
| WorldCat Search API v2 | Rejected | Requires an OCLC member subscription [6]. |
| eBay Browse API | Deferred | Free with a developer account and has a used filter [7]. Doesn't produce screenshots; could cross-check prices later. |
| Amazon PA-API / Creators API | Rejected | PA-API 5 retired in 2026; the Creators API needs an Associates account [8]. |
| AbeBooks Search Web Services | Rejected | Needs affiliate approval, forbids scraping, 24 h cache limit [9]. |
| Paid Lens/SERP APIs (SerpApi etc.) | Rejected | Costs money; the vendor is being sued by Google over SearchGuard circumvention [1]. |
| Automated captcha solving | Rejected | Detection evasion; legal risk ([1]); human solving is free at this volume. |
| Plain HTTP scraping of shops | Rejected | eBay returns 403 (Akamai), ThriftBooks 406; screenshots need a browser anyway. Amazon's Conditions of Use forbid robots [10]. |
| pandas for Excel | Rejected | Can't write per-cell hyperlinks or currency formats; openpyxl can. |
| Drive service account | Rejected | Accounts created after 2025-04-15 have no storage quota [11]; OAuth as the owner is simpler. |

## Known risks

- **Lens automation:** Google may escalate captchas or block the browser profile. Mitigations: slow pacing, a persistent profile, a human in the loop. Fallback: the Claude adapter (paid, needs approval) or more manual review.
- **Shop protection:** shop sites may block. Mitigations: a real browser, slow pacing, cooldowns, and recording blocked sites instead of treating them as "no offers".
- **Old and East-European books:** these often have no ISBN and sparse catalogue data, so expect more review items and more `year?` values.

## Sources

1. Google v. SerpApi, DMCA suit (Dec 2025): https://www.searchenginejournal.com/google-files-dmca-suit-targeting-serpapis-serp-scraping/563847/
2. Inside SearchGuard: https://searchengineland.com/inside-google-searchguard-467676
3. Claude vision, image token cost: https://platform.claude.com/docs/en/build-with-claude/vision
4. Open Library API: https://openlibrary.org/developers/api
5. Google Books API: https://developers.google.com/books/docs/v1/using
6. WorldCat Search API: https://oclc.org/developer/api/oclc-apis/worldcat-search-api.en.html
7. eBay Browse API filters: https://developer.ebay.com/api-docs/buy/ref-buy-browse-filters.html
8. Amazon PA-API 5 deprecation: https://affiliate-program.amazon.com/creatorsapi/docs/en-us/paapiv5-deprecation
9. AbeBooks Search Web Services licence: https://www.abebooks.com/docs/AffiliateProgram/WebServices/terms-printable.shtml
10. Amazon Conditions of Use (robots / data mining): https://conductatlas.com/platform/amazon/amazon-conditions-of-use/provision/CA-P-018441/prohibition-on-data-mining-and-scraping-tools/
11. Service accounts have no storage quota: https://fivetran.com/docs/activations/destinations/available-destinations/google-drive/troubleshooting/service-accounts-storage-quota
