# Run guide

How to go from a folder of book photos to `output/catalogue.xlsx`, written for someone who has not run
WhatTheBook before. Every command runs from the repo root. Stages cache per item in `work/state.db`, so
you can stop at any point (Ctrl-C, closed laptop, killed process) and run the same command again: see
[Stopping and resuming](#stopping-and-resuming).

Machine time is set by the pacing in `config.toml`: Lens waits 25–45 s per photo (about 45 min for 75
photos); the shops wait 8–15 s per request (M4: about 106 min of site attempts for 69 books in the old
sequential mode; the parallel default is faster); the Drive upload took about 40 min for 161 files. Two
steps need a human: the review queue and the proof sheet.

## 1. One-time setup

| What | How | Check |
|---|---|---|
| Python deps | `uv sync` | `uv run pytest` → all pass, offline, ~15 s |
| Chromium | the path in `config.toml` `[browser] binary` (default `/usr/bin/chromium`) | `/usr/bin/chromium --version` |
| `.env` | `cp .env.example .env`; set `WTB_DRIVE_FOLDER_ID` (the part after `/folders/` in the shared folder's URL). Leave `ANTHROPIC_API_KEY` empty: paid, never used without the owner's approval | — |
| rclone (Drive upload only) | install rclone; `rclone config` → new remote named `wtb`, type `drive`, scope `drive` (full: `drive.file` cannot write into a folder someone else owns), `root_folder_id` = `WTB_DRIVE_FOLDER_ID`; sign in once in the browser | `rclone lsjson wtb: --dirs-only` lists the folder |
| Photos | one folder of `.jpg/.jpeg/.png/.webp`; one book per photo, or several photos of one book taken within 3 minutes (they are grouped). Keep them under `.local/` (never committed) | — |

The browser is **visible** on purpose. The first live run creates `.browser-profile/` (cookies, consent,
eBay delivery location); the parallel offers run copies it once per site to `.browser-profile-<site>/`.
If a site shows a cookie banner or a location prompt the first time, answer it by hand in that window.

## 2. The batch flow (M7, M8)

Put the photos in `batches/<batch>/photos/` (the folder name is the batch name: letters, digits, `.`,
`_`, `-`). Then run these commands in order. Each one tells you the next. `uv run wtb status <batch>` shows
which gates are done at any point.

**Everything of a batch is in `batches/<batch>/`** (since 2026-12-08; `src/whatthebook/layout.py`), and its
`README.md` maps it and says where the batch stands:

```
batches/<batch>/
  README.md, index.html   the map and the gates; one card per book (photo → identification → sites → screenshots)
  photos/                 the input
  1-identify/             review.xlsx (gate 2.1) + review_thumbs/, books.csv, books.json, exceptions.csv, summary.json
  2-capture/              proof.xlsx (gate 2.2) + proof/, screens/ (priced screenshots), rejected/, unused/, qa/,
                          attempts.csv, books.csv, exceptions.csv, summary.json
  3-report/               <batch>_<YYYY-MM-DD>/ and .zip (the deliverable)
  logs/                   lens.log, offers.log: every live run of this batch, appended
```

Batches made before 2026-12-08 were spread over `inbox/`, `work/batches/`, `output/offers/` and `reports/`:
`uv run wtb batch migrate --dry-run` shows what would move, `uv run wtb batch migrate` moves it (it refuses
while another `wtb` command runs, backs up `work/state.db` first, and keeps the gates confirmed).

| Step | Command | Live? | What you do |
|---|---|---|---|
| 1 identify | `uv run wtb identify BATCH` | yes (Lens, only for photos not cached; the browser opens only then) | wait; it writes the gate sheet `batches/BATCH/1-identify/review.xlsx` with **every** book |
| 2 gate 2.1 | open the gate sheet, give every row an `action` (rows the program is sure about say `accept` already; check them; the rows on top are the ones it is unsure about), save, then `uv run wtb confirm identify BATCH` | no | read the split it prints (priced / exceptions / rejected), answer `y` |
| 3 capture | `uv run wtb capture BATCH` | yes (5 shops in parallel) | wait; it ends by writing the proof sheet `batches/BATCH/2-capture/proof.xlsx`. If sites were blocked, run it again |
| 4 gate 2.2 | fill `Ваш висновок` for every row of the proof sheet (`✓ так`, or `✗ …` and a reason, from the dropdown; other text is refused), save, then `uv run wtb confirm capture BATCH` | no | read the counts, answer `y`. If you rejected a price, run `capture` again (it tries the next site) and confirm again |
| 5 report | `uv run wtb report BATCH` | no (seconds) | it builds `batches/BATCH/3-report/BATCH_YYYY-MM-DD/` and its `.zip`, then checks every link and file (must say 0 problems) |
| 6 confirm report | open `batches/BATCH/3-report/BATCH_YYYY-MM-DD/index.html` and `table.xlsx`, then `uv run wtb confirm report BATCH` | no | it re-checks the newest folder; answer `y` |
| 7 publish | `uv run wtb publish BATCH` | yes (Drive, rclone) | it **asks** before creating the Drive folder `BATCH_YYYY-MM-DD/` in the shared folder, uploading the screenshots into `BATCH_YYYY-MM-DD/screenshots/` and sharing the folder by link (one call; everything in it inherits it); then it writes `table-online.xlsx` into the report folder (links to those screenshots), checks it, rebuilds the zip and **asks** again before uploading it to `BATCH_YYYY-MM-DD/`. It reads the sha256 back and opens 5 links with no Google session. Everything it prints, the questions and answers and the upload progress (`uploaded k/N <file>`, rclone's stats with % and ETA every 30 s, rate-limit notices) is also appended to `batches/BATCH/logs/publish.log`; follow it with `tail -f`. Ctrl+C stops rclone too; rerun to resume |

A gate is recorded only after `y`. If what it confirmed changes later (a book edited, an offer redone), the
gate shows `stale` and the next step refuses until you confirm again. Nothing is deleted.

Existing photo folders: `uv run wtb batch adopt NAME --from DIR` copies them into `batches/NAME/photos/`. The M3
photos are batch `m3-75`: `uv run wtb batch adopt m3-75 --from .local/assets/books_photos`. Everything is
reused from the cache (Lens, lookups, decisions, prices, verdicts), so steps 1–4 take seconds.

**The report folder** is the deliverable. It is self-contained: `index.html` (start here), `table.xlsx` (the
catalogue; each price opens its screenshot in `screenshots/`), `photos/P###.jpg` (the batch's photos, renamed by
their ID), `screenshots/` (one flat folder; each file name starts with the book's `B###_`), `manifest.json` (sha256 of every file) and `README.txt`.
All links are relative, and nothing loads from the internet, so the folder or the unzipped zip works at any
path. To check a copy somewhere else (e.g. after unzipping): `uv run wtb report-check DIR`; add
`--against output/catalogue.xlsx` to compare `table.xlsx` with the Drive-mode catalogue. Rebuilding on the same
day replaces that day's folder and zip once the new one is complete.

**Online copy (step 7).** `table-online.xlsx` is `table.xlsx` with each price link opening the Drive file of that
screenshot in the batch's Drive folder and the `meta` row `посилання` saying so; nothing else differs. On Drive:
`<shared folder>/BATCH_YYYY-MM-DD/screenshots/B###_*.jpg` and `BATCH_YYYY-MM-DD/table-online.xlsx`; the folder is shared
"anyone with the link can view", so both open for anyone with a link (`[publish] share = "files"` shares only
each screenshot instead: one slow Drive call per file, about 25 s each with rclone's shared client). A rebuilt report needs `wtb publish` again
(`wtb status` shows `publish stale`); a file with other bytes at the same path is uploaded as `…-<sha8>`, never
over the old one. Answering `n` uploads nothing and records nothing; the local file stays. Batch
`test-11-27-75` is in `test-11-27-75_2026-11-27/` (re-published 2026-11-27; its first M9 copy stays in the M5 folder).

The steps below are the single stages the batch flow is built on. They still work on their own, writing into
`output/` for books that belong to no batch; `wtb offers --book ID` on a book of a batch captures into that
batch's `2-capture/`, and `offers-report`, `index` and `qa sample` take `--batch BATCH`.

## 3. The run, stage by stage

Replace `PHOTOS` with your photo folder (the M3 set is `.local/assets/books_photos`).

| # | Command | Live? | What it does | Check before going on |
|---|---|---|---|---|
| 0–4 | `uv run wtb run PHOTOS` | yes (Google Lens) | ingest (hash, EXIF rotation, `work/norm/`), Lens per photo, Open Library / Google Books lookups, scoring and grouping, writes `output/identify/` and the review queue `work/review.xlsx` | `output/identify/summary.json`: `photos_covered` = number of photos, `lens_failed` empty; log in `output/logs/lens.log` |
| review | open `work/review.xlsx`; for every row set `action` (accept, override with the corrected fields, reject, exception, or add for a book the pipeline missed); save; then `uv run wtb review import --src PHOTOS` | no | applies the human decisions, rewrites `output/identify/books.csv` | "statuses now:" has no `pending_review` left |
| 5–6 | `uv run wtb offers` | yes (5 shops, one browser per shop in parallel) | cheapest qualifying **used** offer per site, 3 sites per book, each with a cleaned, outlined screenshot; writes `output/offers/` and `output/index.html` | last log line `summary:`; `output/offers/summary.json` → `blocked_or_error` empty (else run `wtb offers` again: only those are retried) |
| audit | `uv run wtb proof build`, open `output/offers/proof.xlsx`, fill `Ваш висновок` for every row (`✓ так` or "✗ reason"; other text is refused), save, `uv run wtb proof import`, then `uv run wtb offers-report` | no | every price → its screenshot, OCR-checked; a ✗ makes the price an exception (never priced) | "rows needing a human look: 0" after build; "no verdict 0" after import |
| 7 | `uv run wtb upload` | yes (Drive via rclone) | uploads exactly the priced screenshots into the dated subfolder of the shared folder and shares each file by link. **Asks** before the first upload and before sharing (the answer is remembered) | last lines `problems 0`, and the 5 random links "open without sign-in" |
| 8 | `uv run wtb export` | no | writes `output/catalogue.xlsx` (sheets Каталог, нема пропозицій, перевірка, винятки, meta), then reopens it and checks every price cell and link | `check: 0 problems` (the command exits 1 otherwise) |

To hand the workbook over, use `wtb publish BATCH` (step 7 above). By hand (the M5 way): `rclone copyto output/catalogue.xlsx wtb:wtb_report-<date>.xlsx` (check that the name is free first: `rclone lsjson wtb: --max-depth 1`).

Open `output/index.html` at any point after stage 5: one card per book, photo → identification → each
site's attempt → price, screenshot, raw pages. `output/README.md` maps every folder.

**Single stages** (same caching): `wtb ingest PHOTOS`, `wtb lens PHOTOS`, `wtb resolve PHOTOS --offline`,
`wtb offers --book <id>`, `wtb offers --sites abebooks,ebay`, `wtb offers-report`, `wtb index`,
`wtb upload --limit 1` (a test file), `wtb export --out other.xlsx`. `uv run wtb <command> --help` lists
every option.

## 4. When a captcha or block appears

The run pauses, the terminal says so, and a desktop notification with a sound repeats every
`[browser] captcha_remind` seconds (60; needs `notify-send`, and `paplay` for the beeps). Solve it **by hand**
in the visible browser window; the run
continues by itself. After `[browser] captcha_max_missed` captchas in a row (2; 0 = never) go unsolved, the run stops by
itself (in `offers` / `capture` only that site stops, the others continue). Wait a few hours and rerun the
same command. After `[browser] captcha_wait` seconds (600) without a solution, the item is cached
as `blocked` and the run moves on; the next run retries it. Never install a solver or a proxy
(CLAUDE.md). 0 captchas were seen on the shops and 1 on Lens across M3–M5.

## 5. Stopping and resuming

Stop any time with Ctrl-C, or kill the process. Rerun **the same command**; nothing else is needed.

Closing the Chromium window by hand also stops the run (since 2026-11-28): a watchdog sees the browser process exit, prints "The browser was closed, so the run stopped" at once, and the program exits within about a minute (SeleniumBase's teardown). Before, a call into the dead browser waited forever. With parallel offers only that site's worker stops; the others go on. The browser closing by itself after the Lens step is normal: `wtb identify` then does the catalogue lookups and scoring without it and prints `[i/N]` per photo, then the gate sheet and the `next:` line.

| Stage | What is cached, per item | After a kill, the rerun… |
|---|---|---|
| ingest | photo (`ingest`, key = sha256 of the file) + `work/norm/<id>.jpg` | skips every photo already ingested |
| Lens | one result per photo (`lens-en`) | skips photos with a non-empty result; retries `blocked`/`failed` |
| candidates/resolve | every HTTP answer from Open Library / Google Books (`work/raw/biblio/`) | recomputes scoring and grouping for all photos (offline, seconds: it is a whole-set step), with no new HTTP request |
| review, proof | owner decisions and verdicts (`review`, `verdict:*`) | keeps them; re-importing the same sheet changes nothing |
| offers | one `SiteAttempt` per (book, site) (`offers:<site>`) | skips `ok`, `none` and `exception`; retries `blocked` and `error`, and the books not reached |
| upload | one `DriveFile` per screenshot sha256 (`drive`) + the folder id | skips uploaded files; a file that reached Drive before the kill but was not recorded is adopted (same name, same sha256), never uploaded twice |
| identify / confirm (batch) | the batch record (`batch`), its book list (`books`, `batch:<name>`), each gate (`gate`, `<batch>:<gate>`) | `identify` reuses every cached result; `confirm` stores nothing until every row has an action and records the gate only after `y` (a kill before that leaves the gate pending: run it again) |
| export, reports, index | nothing (rebuilt from the cache) | rewrites the file. Every report, workbook, normalised photo and screenshot is written to a temporary file and renamed, so a kill never leaves a half-written `catalogue.xlsx` |

To redo on purpose: `wtb lens PHOTOS --redo`, `wtb offers --redo [--book ID]` (ignores the cached
attempts). A price wrongly captured: `wtb offers-exception BOOK_ID SITE --reason "..."`, never edit the
workbook by hand.

**Checked in M6:** `wtb ingest` on the 75 real photos, killed with SIGKILL after 25 photos in a scratch
cache: the rerun ingested the other 50 and left all 25 `updated_at` stamps unchanged; a third run
recomputed 0 of 75 (1.7 s). `tests/test_resume_offline.py` repeats the SIGKILL test on synthetic photos
in every `uv run pytest` and interrupts offers, Lens and upload with fakes. Report:
[milestones/m6-hardening.md](milestones/m6-hardening.md).

**Scratch cache:** `WTB_WORK_DIR=/some/dir uv run wtb ...` uses another `work/` (and `state.db`) without
touching the real one. `output/` is not redirected, so use it for offline stages (ingest, resolve).

## 6. Adding photos later

Put the new photos in the same folder and run the stages again in order (`run`, review import, `offers`,
proof, `upload`, `export`). Only the new photos and books are searched; existing prices and Drive links
stay. A recapture is uploaded under a new name (`<name>-<sha8>.jpg`): a file a workbook already links to
is never overwritten.

## 7. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `no resolved books cached` | run `wtb run PHOTOS` (or `wtb resolve PHOTOS`) first |
| `N screenshots missing` in upload | a screenshot in `batches/<batch>/2-capture/screens/` (or `output/offers/screens/`) was moved or deleted; `wtb offers-report` then `wtb offers --book ID` recaptures it |
| upload fails with an OAuth error | rclone's shared Google client ID is being retired during 2026; fallbacks in [stages/upload-export.md](stages/upload-export.md) |
| `check: N problems` after export | the listed cells disagree with their screenshot or link; do not hand-edit, fix the cause (usually a missing upload) and export again |
| Google Books `daily quota exhausted` | the client stops calling it for the rest of the run; rerun the next day, or add a free `GOOGLE_BOOKS_API_KEY` |
| a shop's worker stopped (browser closed) | only that shop stops; its books stay pending; rerun `wtb offers` |

Before calling a milestone or a delivery done, run `/verify` (see `.claude/skills/verify/`).
