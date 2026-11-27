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

## Resumability

- **Cache:** every stage writes its result to SQLite (`work/state.db`), keyed by `(item_id, stage, stage_version)`. Large artefacts (raw HTML, screenshots, normalised photos) are files under `work/`, and the database stores their paths.
- **Idempotent stages:** a stage skips items that already have a cached result for the current `stage_version`. Bumping a stage's version, or `--redo <stage>`, recomputes that stage and invalidates what depends on it.
- **Failure handling:** a crash, block or Ctrl-C loses at most the item in progress. A stage records `status = ok | blocked | failed | pending_review`, so a later run retries only what is not `ok`.
- **Offline replay:** raw responses are kept so that parsers and scoring can be re-run with `--offline` without touching live sites. The same files become test fixtures.

## Browser

- **Session:** one visible Chromium, driven by SeleniumBase UC/CDP mode with a persistent profile in `.browser-profile/` (git-ignored). One browser per domain: identification is sequential; offers run one browser (own profile copy) per site in parallel, never two tabs on one domain.
- **Pacing:** a per-domain minimum interval with random jitter (Google 25–45 s, shops 8–15 s) and a per-session cap per domain, all in `config.toml`.
- **Blocks:** each site module provides DOM signatures for captcha or block pages. When one is detected:
  - **Attended mode (default):** beep, print a prompt and wait for the user to solve it in the window, then re-check.
  - **After 2 failed attempts:** the domain cools down for 30 min. The run continues with other domains or items and retries later.
  - **Unattended mode (`--unattended`):** mark the item `blocked` and move on.
- **Never:** automated captcha solvers, proxy rotation or fingerprint spoofing beyond what SeleniumBase UC mode does by default.

## Package layout

```
src/whatthebook/
  models.py        pydantic models (data-model.md)
  config.py        loads config.toml + .env
  store.py         SQLite cache: get/put by (item, stage, version), status queries
  browser.py       SeleniumBase session, per-domain pacing, captcha pause
  cli.py           typer app: `wtb <stage>`, `wtb run`, `wtb eval identify`, `wtb review import`, `wtb index`
  stages/          ingest, lens, candidates, resolve, review, offers, capture, upload, export
  sites/           abebooks, amazon, ebay, worldofbooks, thriftbooks
                   (search URL, result parser, cleaner, element locators, block signatures)
  biblio/          openlibrary, googlebooks clients (httpx, cached)
  llm/claude.py    optional identification adapter; disabled unless key present and enabled in config
```

Stages are plain functions over models plus the store, which is what keeps them reusable outside the CLI.

## Files on disk

```
work/                         cache (git-ignored); the source of truth for every run
  state.db                      every stage result, keyed by (item_id, stage)
  norm/<photo_id>.jpg           normalised photos (photo_id = sha256 of the file, 12 hex)
  raw/lens/<photo_id>_en_all.*  Google Lens page per photo (html, png, txt)
  raw/biblio/                   Open Library / Google Books responses
  raw/offers/<book_id>/         <site>_search.html, <site>_item.html (<site>_error.html on failure)
  review.xlsx                   human review queue
output/                       generated reports (git-ignored), rebuilt from work/state.db
  index.html, README.md         the map: book -> photo -> identification -> attempts -> screenshots
  catalogue.xlsx                the deliverable (`wtb export`); price links open the Drive copies (`wtb upload`)
  identify/                     books.csv/json, exceptions.csv, summary.json, eval/, qa/
  offers/                       attempts.csv, books.csv, exceptions.csv, summary.json,
                                screens/ (priced only), rejected/, unused/, qa/
  logs/                         <command>.log, appended per live run with a header line
  spikes/                       M1-M2 spike outputs
```
`wtb index` (also run by `wtb offers` and `wtb offers-report`) writes `output/index.html` and `output/README.md`.

## Configuration and secrets

- `config.toml` (committed): sites and their priority, storefront URLs, pacing, thresholds, Open Library contact email (left blank for the user to fill in).
- `.env` (git-ignored): `ANTHROPIC_API_KEY` (optional, off by default), `GOOGLE_BOOKS_API_KEY` (optional), `WTB_DRIVE_FOLDER_ID` (the shared Drive folder, for reference; rclone holds it as `root_folder_id`).
- Drive access is the rclone remote `wtb` (`config.toml` `[upload]`); its OAuth token lives in rclone's own config (`~/.config/rclone/rclone.conf`), outside the repo.
