# Architecture

## Pipeline

```
photos/ ─▶ 0 ingest ─▶ 1 lens ─▶ 2 candidates ─▶ 3 resolve ─▶ 4 review ─▶ 5 offers ─▶ 6 capture ─▶ 7 upload ─▶ 8 export
                         │                                       ▲   (human)              │
                         └── Google Lens in Chromium             └── review.xlsx           └── 5 sites in Chromium
```

| # | Stage | Input | Output | Doc |
|---|---|---|---|---|
| 0 | ingest | photo files | `Photo` + normalised copy | [stages/identification.md](stages/identification.md) |
| 1 | lens | `Photo` | `LensResult` | [stages/identification.md](stages/identification.md) |
| 2 | candidates | `LensResult` | `Candidate[]` | [stages/identification.md](stages/identification.md) |
| 3 | resolve | photos + candidates | `Book` (grouped, scored) | [stages/identification.md](stages/identification.md) |
| 4 | review | low-confidence `Book` | `ReviewDecision` | [stages/identification.md](stages/identification.md) |
| 5 | offers | `Book` | `Offer` per site | [stages/offers-capture.md](stages/offers-capture.md) |
| 6 | capture | `Offer` | `Screenshot` (run together with 5 by `wtb offers`; stored as `SiteAttempt`) | [stages/offers-capture.md](stages/offers-capture.md) |
| 7 | upload | `Screenshot` | `DriveFile` | [stages/upload-export.md](stages/upload-export.md) |
| 8 | export | everything | `.xlsx` | [stages/upload-export.md](stages/upload-export.md) |

Data models are in [data-model.md](data-model.md).

## Batches and gates (M7)

The stages above are wrapped by a batch flow (`cli_batch.py`, `stages/batch.py`). A batch is one folder,
`batches/<batch>/`, with its photos in `photos/`; every path of a batch comes from `layout.BatchPaths`, so a
batch command writes nothing outside that folder except the shared cache `work/` (see
[Files on disk](#files-on-disk)). Its record in `work/state.db` (stage `batch`) holds the folder, the photo IDs `P###` (by
time taken, then name) and the book IDs `B###` (catalogue order). They are assigned at gate 2.1 and never
renumbered. Its book list is cached under `books`/`batch:<name>`. `wtb capture` also makes it the current
`_all` list, which `offers-report`, `index`, `proof` and `export` read. A book belongs to exactly one batch (its id comes from its
photos' bytes), so `wtb offers --book ID` captures into the book's own batch folder.

| Gate | Recorded by | Fingerprint (stale when it changes) | Needed by |
|---|---|---|---|
| identify (2.1) | `wtb confirm identify`: every book of the gate sheet has an action, none pending | every book's id, status, author, title, volumes, language, publisher, year, quantity, ISBN, photos | `capture`, `confirm capture` |
| capture (2.2) | `wtb confirm capture`: every price has an accepted verdict that matches the offer | every priced book's attempts in use (price, offer URL, screenshot sha256) and their verdicts | `report`, `confirm report` |
| report | `wtb confirm report`: the newest report folder was built from the current content and passes `check_report` | both gates' fingerprints and the P###/B### IDs (stored in the report's `manifest.json`) | `publish` (M9) |

`wtb publish` is not a gate: it records stage `publish`/`<batch>` (report folder, `table-online.xlsx` sha256,
the batch's Drive folder, the workbook's Drive name and ID) after the upload and the link checks; stage
`publish-drive`/`<batch>` caches every file placed in the batch's Drive folder (`<batch>_<YYYY-MM-DD>/`, config [publish] folder). `wtb status` shows it `stale` when the newest report
folder or its `table-online.xlsx` is no longer the one published.

Screenshot names are unique across batches: slugs come from every known book (all batches), and
`offers-report` never moves another batch's priced screenshot to `unused/`.

## Resumability

- **Cache:** every stage writes its result to SQLite (`work/state.db`), keyed by `(item_id, stage, stage_version)`. Large artefacts (raw HTML, screenshots, normalised photos) are files under `work/`, and the database stores their paths.
- **Idempotent stages:** ingest, Lens, offers and upload skip items that already have a final cached result for the current `stage_version` (offers: `ok`, `none`, `exception`; Lens: a non-empty `ok`). Candidates and resolve are whole-set steps (grouping looks across photos): they recompute every run, offline and in seconds, from the cached Lens results and HTTP answers. Bumping a stage's version, or `wtb lens --redo` / `wtb offers --redo`, recomputes that stage; dependent stages are not invalidated automatically (rerun them in order, see [run-guide.md](run-guide.md)).
- **Failure handling:** a crash, block, Ctrl-C or SIGKILL loses at most the item in progress: each result is committed to SQLite as soon as it exists. A stage records `status = ok | none | blocked | failed | error | pending_review`, so a later run retries only what is not final. Verified in M6 by killing `wtb ingest` mid-stage (`tests/test_resume_offline.py`, [milestones/m6-hardening.md](milestones/m6-hardening.md)).
- **Crash-safe files:** reports, workbooks (`catalogue.xlsx`, `proof.xlsx`, `review.xlsx`), `index.html`, normalised photos, screenshots and the HTTP cache are written to a temporary file and renamed into place (`fsutil.atomic_path`), so a kill never leaves a half-written file that a later stage or the owner would read.
- **Scratch cache:** `$WTB_WORK_DIR` replaces `[paths] work_dir` for one command (tests and resume checks use it; `output/` is not redirected).
- **Offline replay:** raw responses are kept so that parsers and scoring can be re-run with `--offline` without touching live sites. The same files become test fixtures.

## Browser

- **Session:** one visible Chromium, driven by SeleniumBase UC/CDP mode with a persistent profile in `.browser-profile/` (git-ignored). One browser per domain: identification is sequential; offers run one browser (own profile copy) per site in parallel, never two tabs on one domain.
- **Pacing:** a per-domain minimum interval with random jitter (Google 25–45 s, shops 8–15 s) and a per-session cap per domain, all in `config.toml`.
- **Blocks:** each site module provides DOM signatures for captcha or block pages. When one is detected:
  - **Wait for a human:** print a prompt, send a desktop notification with a sound (repeated every `captcha_remind` seconds) and re-check until the user solves it in the window.
  - **Not solved within `captcha_wait`:** mark the item `blocked` and move on; the next run retries it. The notification counts the captchas missed in a row.
  - **`captcha_max_missed` (2) missed in a row:** the run stops; in parallel offers only that site's worker stops. The owner reruns the command later.
  - **No automatic cooldown, retry or unattended mode.**
- **Never:** automated captcha solvers, proxy rotation or fingerprint spoofing beyond what SeleniumBase UC mode does by default.

## Package layout

```
src/whatthebook/
  models.py        pydantic models (data-model.md)
  config.py        loads config.toml + .env
  store.py         SQLite cache: get/put by (item, stage, version), status queries
  browser.py       SeleniumBase session, per-domain pacing, captcha pause
  cli.py           typer app: `wtb <stage>`, `wtb run`, `wtb eval-identify`, `wtb review import`, `wtb index`
  cli_batch.py     the batch flow: `wtb batch`, `identify`, `confirm`, `capture`, `report`, `status`
  layout.py        where every file of a batch lives (`BatchPaths`)
  stages/          ingest, lens, candidates, resolve, review, offers, capture, upload, export, batch, report,
                   proof, publish, index, migrate
  sites/           abebooks, amazon, ebay, worldofbooks, thriftbooks
                   (search URL, result parser, cleaner, element locators, block signatures)
  biblio/          openlibrary, googlebooks clients (httpx, cached)
  llm/claude.py    optional identification adapter; disabled unless key present and enabled in config
```

Stages are plain functions over models plus the store, which is what keeps them reusable outside the CLI.

## Files on disk

```
batches/<batch>/              everything of one batch (git-ignored), in the order of the flow (layout.py)
  README.md                     the map + gates + next command (rewritten by every batch command and `wtb status`)
  index.html                    one card per book: photo -> identification -> attempts -> screenshots -> raw pages
  photos/                       the input photos
  1-identify/                   review.xlsx (gate 2.1) + review_thumbs/, books.csv/json, exceptions.csv, summary.json
  2-capture/                    proof.xlsx (gate 2.2) + proof/ (its images), screens/ (priced only), rejected/,
                                unused/, qa/, attempts.csv, books.csv, exceptions.csv, summary.json
  3-report/                     <batch>_<YYYY-MM-DD>/ (self-contained, relative links only: index.html, table.xlsx,
                                README.txt, manifest.json, photos/P###.jpg (+ small/), screenshots/B###_<Title>-<Site>-<n>.jpg)
                                and <batch>_<YYYY-MM-DD>.zip, the deliverable
  logs/                         lens.log, offers.log: every live run of this batch, appended with a header line
work/                         the shared cache (git-ignored), never opened by hand; the source of truth for every run
  state.db                      every stage result, keyed by (item_id, stage)
  norm/<photo_id>.jpg           normalised photos (photo_id = sha256 of the file, 12 hex)
  raw/lens/<photo_id>_en_all.*  Google Lens page per photo (html, png, txt)
  raw/biblio/                   Open Library / Google Books responses
  raw/offers/<book_id>/         <site>_search.html, <site>_item.html (<site>_error.html on failure)
  review.xlsx                   human review queue (legacy `wtb run`)
output/                       the pre-batch single-stage commands for books in no batch (git-ignored)
  index.html, README.md         `wtb index` without --batch
  catalogue.xlsx                `wtb export` (M5); price links open the Drive copies (`wtb upload`)
  identify/, offers/, logs/     `wtb run` / `wtb offers` / `wtb proof build` on the current book list
  spikes/                       M1-M2 spike outputs
```
Before 2026-12-08 a batch was spread over `inbox/<batch>/`, `work/batches/<batch>/`, `output/offers/`
(`proof-<batch>.xlsx` and the shared `screens/`) and `reports/`; `wtb batch migrate` moves it into
`batches/<batch>/` and rewrites the cached paths (`stages/migrate.py`).
`wtb index --batch B` (also run by `wtb capture` and `wtb offers-report --batch B`) writes `batches/B/index.html`; without `--batch`, `output/index.html` and `output/README.md`.

## Configuration and secrets

- `config.toml` (committed): sites and their priority, storefront URLs, pacing, thresholds, Open Library contact email (left blank for the user to fill in).
- `.env` (git-ignored): `ANTHROPIC_API_KEY` (optional, off by default), `GOOGLE_BOOKS_API_KEY` (optional), `WTB_DRIVE_FOLDER_ID` (the shared Drive folder, for reference; rclone holds it as `root_folder_id`).
- Drive access is the rclone remote `wtb` (`config.toml` `[upload]`); its OAuth token lives in rclone's own config (`~/.config/rclone/rclone.conf`), outside the repo.
