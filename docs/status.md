# Status

Update this file at the end of every work session and milestone. A new session starts here.

**Last updated:** 2026-12-08

| Milestone | State | Notes |
|---|---|---|
| M0 Setup | done | initial commit 4688fcf |
| M1 Spike: identification | **done** (2026-11-26) | Free method: Lens + English text query + rules-v2 parser + Open Library. Dev 10/10, held-out 11/11 work; 0 confident-wrong after fixes; re-verified 2026-11-26 after the evaluator and title-alternative fixes (same numbers); edition is Google's guess → most rows flagged "verify edition". Report: docs/spikes/m1-identification.md |
| M2 Spike: screenshots | **done** (2026-11-26) | Run 5: 10/15 clean by visual audit (11/15 automatic); every site ≥1; 0 captchas. Fixed 6 issues found by the visual audit (incl. a wrong-edition page, now caught by an ISBN-on-page check). Open: ThriftBooks edition pinning; 'cheapest' not machine-verified. Report: docs/spikes/m2-screenshots.md |
| M3 Identify all | **done** (2026-11-26) | 75/75 photos → 72 books: 2 auto, 65 auto_flagged, 5 review (bar ≤ 15); spot-check 10/10 right; 1 captcha. Fixed: silent empty Lens page, unknown language, anthology author. Owner review imported: 2 accepted, 4 exceptions (sets, journal, Mörike); 69 books go to M4. Report: docs/milestones/m3-identify-all.md |
| M4 Offers + capture | **done** (2026-11-27) | 69 books: 44 with 3 prices, 11 with 2, 7 with 1, 7 no offers; 161 prices (USD 149, GBP 9, EUR 3), every one with a passing screenshot; 0 blocked/error; 0 captchas; 2 wrong-edition prices moved to price exceptions. Parallel per-site browsers added. Report: docs/milestones/m4-offers-capture.md |
| M5 Drive + export | **done** (2026-11-27) | 161/161 screenshots uploaded through rclone into `WhatTheBook screenshots 2026-11-27` in the shared folder, each shared by link (owner approved: test file, then all); `output/catalogue.xlsx`: Каталог 62, нема пропозицій 7, перевірка 0, винятки 4, meta; every price cell numeric, currency-formatted, linked to its own Drive file; H empty, I matches; re-check 0 problems. Report: docs/milestones/m5-drive-export.md |
| M6 Hardening | **done** (2026-11-27) | Real kill: `wtb ingest` on the 75 photos SIGKILLed after 25 (scratch cache); rerun finished 75/75 with 0 of the 25 `updated_at` stamps changed; third run recomputed 0/75. Offline suite 62 passed (incl. `tests/test_resume_offline.py`). Crash-safe writes (temp + rename) for the HTTP cache, workbooks, reports, photos, screenshots; `WTB_WORK_DIR` scratch cache. Run guide: docs/run-guide.md. Catalogue rebuilt offline: identical to M5. Report: docs/milestones/m6-hardening.md |
| M7 Batches + gates | **done** (2026-11-27) | Batch `test-11-27-75` (the 75 M3 photos, adopted into `inbox/`), real cache: identify 0 Lens queries, browser not opened; gate sheet 73 rows (6 M3 decisions unchanged, 67 confirmed as proposed); gate 2.1 → 69 priced + 4 exceptions = M3, IDs P001–P075 / B001–B073; capture: nothing to do, proof 161 rows, 0 empty verdicts; gate 2.2: 161 accepted. Catalogue rebuilt equal to M5 (0 differences). Offline suite 72 passed. Report: docs/milestones/m7-batches-gates.md |
| M8 Report folder | **done** (2026-11-27) | `wtb report test-11-27-75` → `reports/test-11-27-75_2026-11-27/` + `.zip` (324 MB): 73 books (Каталог 62, нема пропозицій 7, винятки 4), 75 photos `P###`, 161 screenshots in `screenshots/B###/`; zip extracted elsewhere: check 0 problems (311 files sha256, 477 page links, 161 workbook links, every screenshot = the attempt's); Chromium file://: 237 requests, 0 failed; 5 random workbook links open their screenshot; `table.xlsx` = M5 catalogue except links and column K. Offline suite 80 passed. Gate `report` confirmed by the owner 2026-11-27 11:49 UTC. Report: docs/milestones/m8-report.md |
| M9 Online publish | **done** (2026-11-27) | `wtb publish test-11-27-75` (owner approved the upload in the session): 161 screenshots already on Drive, 0 uploaded; `table-online.xlsx` written into the report folder: 161 price links, each = the shared Drive file of its screenshot's sha256 (cache), all 161 IDs in the Drive listing with that sha256; uploaded as `test-11-27-75_2026-11-27_table-online.xlsx` next to the screenshots, sha256 read back equal (listing and `rclone cat`); 5+5 links open with no session (titles name their own screenshot); differs from `table.xlsx` only in link targets, links = M5 catalogue. Zip rebuilt, extracted check 0 problems. Offline suite 87 passed. Report: docs/milestones/m9-publish.md |

Summary of M1–M2: [milestones-1-2-conclusion.md](milestones-1-2-conclusion.md).

**Where results are:** the deliverable is the report folder `reports/test-11-27-75_2026-11-27/` (open `index.html`; `table.xlsx` links each price to its screenshot in the folder) and its `.zip`. The Drive-mode catalogue `output/catalogue.xlsx` (price links open the Drive screenshots) stays as the M5 record. Online: `table-online.xlsx` (the report's workbook with Drive links) is in the report folder and on Drive as `WhatTheBook screenshots 2026-11-27/test-11-27-75_2026-11-27_table-online.xlsx` (M9, sharing unchanged). An earlier hand copy of the M5 catalogue is in the shared folder as `wtb_report-2026-11-27.xlsx`. Open `output/index.html` (one card per book: photo → identification → each site's attempt → price, screenshot, raw pages); `output/README.md` maps the folders. Live-run logs: `output/logs/`. Before M5, `output/offers/proof.xlsx` (`wtb proof build`) proves every price link: 161/161 confirmed by OCR. Owner verdicts imported 2026-11-27: all 161 accepted, 0 rejected, so all 62 priced books are edition-confirmed (no "видання не підтверджено"). *A Coffin for Dimitrios* (Carroll & Graf ISBN, Vintage-style cover in the photo) is accepted by the owner as long as the price is outlined; its AbeBooks screenshot had no outline (the marker landed on a 1-px screen-reader copy of the price), so the capture now skips such copies and that one attempt was recaptured: same offer, US$ 3.38, outlined. Layout: [architecture.md](architecture.md#files-on-disk).

## Batches (from `uv run wtb status <batch>`, 2026-12-08)

| Batch | Photos / books | Gates | Report | Next |
|---|---|---|---|---|
| `test-11-27-75` | 75 / 73 | identify, capture, report done; published 2026-11-27 | `batches/test-11-27-75/3-report/test-11-27-75_2026-11-27/` (per-book `screenshots/B###/` layout) | — |
| `test-100a` | 48 / 48 | all done; published 2026-11-30 | `batches/test-100a/3-report/test-100a_2026-11-30/`: Каталог 41, нема пропозицій 7, винятки 0; 109 screenshots | — |
| `test-100b` | 52 / 52 | all done; published 2026-11-30 | `batches/test-100b/3-report/test-100b_2026-11-30/`: Каталог 47, нема пропозицій 5, винятки 0; 126 screenshots | — |
| `photos-244` | 243 / 241 | identify done 2026-12-05 (240 to price, 1 exception; 208 auto_flagged, 28 accepted, 4 auto); capture stopped by the owner 2026-12-08 (359 screenshots so far, cached) | — | `uv run wtb capture photos-244` (resumes), then the owner fills `batches/photos-244/2-capture/proof.xlsx` and runs `wtb confirm capture photos-244` |

`wtb batch list` also shows `test-100`: a batch record with 0 photos and no `inbox/test-100/` folder (likely superseded by `test-100a`/`test-100b`); harmless, ignore it unless the owner says otherwise.

Since 2026-11-28 (in git, not milestones): captcha notifications and stop after 2 missed, flat report screenshots `B###_*`, run stops when the browser window is closed, per-photo progress in identify, strict proof verdicts, hand-added books kept in their photo's batch, volumes of one set kept apart, gate-sheet photo cells link the original photo. Offline suite: 140 passed (2026-12-08).

**Batch folder layout (2026-12-08, owner):** every file of a batch now lives in `batches/<batch>/` (`photos/`, `1-identify/review.xlsx`, `2-capture/proof.xlsx` + `screens/`, `3-report/`, `logs/`, `index.html`, `README.md`; `src/whatthebook/layout.py`). Migrated with `uv run wtb batch migrate` on 2026-12-08 14:53: 2812 files moved (419 photos, 855 screenshots, 1518 proof images, 6 report entries, 14 gate/proof files), 816 cached attempt paths rewritten, backup `work/state.db.bak-2026-12-08-1453-before-batch-layout`; all gates unchanged, `wtb report-check` 0 problems on all three reports, a second run moved nothing. Logs from before stay in `output/logs/`; 17 orphan rejected captures stay in `output/offers/rejected/`. Offline suite: 146 passed.

**Exception photos (2026-12-08, owner):** `wtb report` copies the photos of every book with no screenshot (no offers, exceptions, unpriced to-check rows) to `exception_photos/B###_P###.jpg` in the report folder and links column K of those rows to them; `wtb publish` uploads `exception_photos/` into the Drive batch folder and `table-online.xlsx` links them there. Checked on a scratch rebuild of `photos-244` (not written over the real report): 31 exception photos (30 no offers + 1 exception), 31 K links, `check_report` 0 problems. The four existing reports and their Drive folders do not have them yet: to add them, `uv run wtb report <batch> --day <its date>` then `uv run wtb publish <batch>` (asks before uploading). Offline suite: 150 passed.

Agent workflow skills (2026-12-08): `.claude/skills/wtb-*` (start, run-batch, fix-result, site-change, change-code, handoff) and `AGENTS.md`. A new session starts with `/wtb-start` and ends with `/wtb-handoff`.

## Open items for the owner
- Should `table-online.xlsx` on Drive be shared by link too? Now it opens for whoever can open the shared folder (a sharing change needs your approval).
- Report zip size: 324 MB, 283 MB of it original photos. Keep, or downscale photos in the report?
- Approve the M2 pass bar in [roadmap.md](roadmap.md).
- Optional: free GOOGLE_BOOKS_API_KEY (needs a Google Cloud project: not available on the owner's organisation account; a personal account could create one).
- Optional: Open Library contact email in `config.toml`.
- Photos #48 and #60: which edition is physically owned is unknown (not scored).
- Exceptions (not priced, research by hand or add photos later): `output/identify/exceptions.csv` (4 books).
- Price exceptions from the M4 audit (wrong edition, not priced): `output/offers/exceptions.csv` (2 prices).
- Optional: approve lower shop pacing (4–7 s instead of 8–15 s) for faster runs; 0 captchas so far.
- Decide whether listings that state no edition (note "рік у пропозиції не вказано") stay accepted.

## Next step
Resume `uv run wtb capture photos-244` (cached attempts are kept; it ends with `batches/photos-244/2-capture/proof.xlsx`), then hand gate 2.2 to the owner (`/wtb-run-batch`).

Earlier (2026-11-27): MVP milestones M0–M9 are done. `wtb publish` now writes one Drive folder per report (`<batch>_<date>/screenshots/B###/` + `table-online.xlsx`) and shares that folder by link in one call (owner 2026-11-27). `test-11-27-75` was re-published in this layout on 2026-11-27 (owner's test): Drive folder `test-11-27-75_2026-11-27`: 161 screenshots, 161 links checked against the Drive listing, workbook sha256 read back equal (`rclone cat` too), 5+5 links open with no session, report check 0 problems. Its screenshots were shared one by one (that run started before folder sharing; ~70 min); the M9 copy in the M5 folder stays. Next: a new batch through the full flow (`inbox/<batch>/` → `wtb identify` … `wtb publish`), or the owner's open items above. Risk: rclone's shared Google client ID is being retired during 2026; fallbacks in stages/upload-export.md.

Since 2026-11-28 (owner): new reports and Drive folders hold the screenshots flat, `screenshots/B###_<Title>-<Site>-<n>.jpg`. The `test-11-27-75` report and Drive folder keep the per-book `screenshots/B###/` layout (not rebuilt).
