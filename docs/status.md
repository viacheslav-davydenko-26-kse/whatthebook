# Status

Update this file at the end of every work session and milestone. A new session starts here.

**Last updated:** 2026-11-27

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

Summary of M1–M2: [milestones-1-2-conclusion.md](milestones-1-2-conclusion.md).

**Where results are:** the catalogue is `output/catalogue.xlsx` (price links open the Drive screenshots). A copy is in the shared Drive folder as `wtb_report-2026-11-27.xlsx`, next to `WhatTheBook screenshots 2026-11-27` (uploaded 2026-11-27 at the owner's request; sha256 checked; sharing unchanged). Open `output/index.html` (one card per book: photo → identification → each site's attempt → price, screenshot, raw pages); `output/README.md` maps the folders. Live-run logs: `output/logs/`. Before M5, `output/offers/proof.xlsx` (`wtb proof build`) proves every price link: 161/161 confirmed by OCR. Owner verdicts imported 2026-11-27: all 161 accepted, 0 rejected, so all 62 priced books are edition-confirmed (no "видання не підтверджено"). *A Coffin for Dimitrios* (Carroll & Graf ISBN, Vintage-style cover in the photo) is accepted by the owner as long as the price is outlined; its AbeBooks screenshot had no outline (the marker landed on a 1-px screen-reader copy of the price), so the capture now skips such copies and that one attempt was recaptured: same offer, US$ 3.38, outlined. Layout: [architecture.md](architecture.md#files-on-disk).

## Open items for the owner
- Approve the M2 pass bar in [roadmap.md](roadmap.md).
- Optional: free GOOGLE_BOOKS_API_KEY (needs a Google Cloud project: not available on the owner's organisation account; a personal account could create one).
- Optional: Open Library contact email in `config.toml`.
- Photos #48 and #60: which edition is physically owned is unknown (not scored).
- Exceptions (not priced, research by hand or add photos later): `output/identify/exceptions.csv` (4 books).
- Price exceptions from the M4 audit (wrong edition, not priced): `output/offers/exceptions.csv` (2 prices).
- Optional: approve lower shop pacing (4–7 s instead of 8–15 s) for faster runs; 0 captchas so far.
- Decide whether listings that state no edition (note "рік у пропозиції не вказано") stay accepted.

## Next step
M8: the self-contained report folder `reports/<batch>_<date>/` (+ zip) for batch `test-11-27-75`, built from cache (`wtb report`, `wtb confirm report`); see roadmap.md. Until then the deliverable is still `output/catalogue.xlsx`. The batch flow is in run-guide.md §2. Risk: rclone's shared Google client ID is being retired during 2026; fallbacks in stages/upload-export.md.
