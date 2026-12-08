# WhatTheBook

Turns a folder of photos of physical books into a priced catalogue. For every book it finds the author,
title, year and quantity, then up to 3 prices for **used copies** from AbeBooks, Amazon, eBay, World of
Books and ThriftBooks. Every price comes with a screenshot of the shop page that shows it (outlined), so
each number can be checked.

The result is a self-contained report folder (an HTML page plus an Excel workbook, with photos and
screenshots) and, optionally, an online copy on Google Drive whose price links open the screenshots.

## How it works

1. **Identify.** Each photo goes through Google Lens in a visible Chromium (SeleniumBase). The Lens text
   is matched against the free Open Library and Google Books catalogues, and a deterministic score picks
   the edition. No paid API is used. Photos of the same book are grouped, but a different language,
   translation or edition is always a different book.
2. **Gate 2.1.** A person checks every book in a gate sheet (accept / override / reject / exception).
3. **Capture.** For each confirmed book, the cheapest qualifying used offer on each site is found. The
   price is outlined in a screenshot, and the screenshot is checked (price visible, right edition, no
   popups).
4. **Gate 2.2.** A person gives a verdict on every price in a proof sheet (the photo next to the shop
   page).
5. **Report.** `batches/<batch>/3-report/<batch>_<date>/` plus a `.zip`: `index.html`, `table.xlsx`, `photos/`,
   `screenshots/`. All links are relative, so the folder works anywhere, offline.
6. **Publish (optional).** One Drive folder per report, `<batch>_<date>/`, holding `screenshots/` and
   `table-online.xlsx` (the same workbook with Drive links). The folder is shared by link.

Every stage caches its results in `work/state.db`, so any command can be stopped and run again without
redoing finished work. Captchas are never solved automatically: the run pauses for a human.

## Requirements

- Python 3.13 and [uv](https://docs.astral.sh/uv/)
- Chromium (path in `config.toml`, `[browser] binary`)
- [rclone](https://rclone.org/) with a Google Drive remote named `wtb`: only needed for publishing

## Setup

```bash
uv sync
uv run pytest            # offline test suite; live tests are opt-in: uv run pytest -m live
cp .env.example .env     # then set WTB_DRIVE_FOLDER_ID if you publish to Drive
```

For Drive, run `rclone config`: create a new remote `wtb`, type `drive`, scope `drive`, `root_folder_id` =
the shared folder's ID. Details are in [docs/run-guide.md](docs/run-guide.md#1-one-time-setup).

## Usage

Put the photos of one batch in `batches/<batch>/photos/`, then run these commands in order. Each one prints
the next step, and `uv run wtb status <batch>` shows where you are. Everything of the batch stays in
`batches/<batch>/` (its `README.md` is the map):

```
batches/<batch>/
  README.md      what is where + the batch's gates and next command
  index.html     one card per book: photo → identification → each site → price, screenshot
  photos/        the input
  1-identify/    review.xlsx (gate 2.1), books.csv, exceptions.csv, summary.json
  2-capture/     proof.xlsx (gate 2.2), screens/ (priced screenshots), rejected/, unused/, attempts.csv, books.csv
  3-report/      <batch>_<date>/ + .zip (the deliverable)
  logs/          lens.log, offers.log, …
```

```bash
uv run wtb identify <batch>           # Lens + catalogue lookups → gate sheet 1-identify/review.xlsx
uv run wtb confirm identify <batch>   # gate 2.1: every book needs an action
uv run wtb capture <batch>            # prices + screenshots (one browser per site) → proof sheet 2-capture/proof.xlsx
uv run wtb confirm capture <batch>    # gate 2.2: every price needs a verdict
uv run wtb report <batch>             # 3-report/<batch>_<date>/ + .zip, link-checked
uv run wtb confirm report <batch>
uv run wtb publish <batch>            # optional: Drive folder <batch>_<date>/ (asks before uploading or sharing)
```

What to check between the commands:

| After | Open | Fill in | Then |
|---|---|---|---|
| `wtb identify <batch>` | `batches/<batch>/1-identify/review.xlsx` | `action` on every row (the top rows have none yet) | `wtb confirm identify <batch>` |
| `wtb capture <batch>` | `batches/<batch>/2-capture/proof.xlsx`, sheet `Перевірка цін` | `Ваш висновок` on every row from the dropdown: `✓ так`, or `✗ …` and a reason (other text is refused) | `wtb confirm capture <batch>` |
| `wtb report <batch>` | `batches/<batch>/3-report/<batch>_<date>/index.html` | nothing: look through it | `wtb confirm report <batch>` |

The proof sheet is written at the very end of `capture`, after the screenshot check (`[i/N] …: ok` lines),
and the last line prints its path. If the run is stopped before that line, there is no sheet yet: run
`wtb capture <batch>` again (found prices and checked screenshots come from the cache).

Other commands: `uv run wtb --help`. The full guide, with stop/resume rules and troubleshooting, is
[docs/run-guide.md](docs/run-guide.md).

## Output

| Where | What |
|---|---|
| `batches/<batch>/3-report/<batch>_<date>/index.html` | start here: one card per book with its photos, identification, and each price next to its screenshot |
| `…/3-report/<batch>_<date>/table.xlsx` | the catalogue: Ukrainian headers; each price cell opens its screenshot |
| `…/3-report/<batch>_<date>.zip` | the same folder, for sending |
| Drive `<batch>_<date>/table-online.xlsx` | the online copy: price links open the screenshots on Drive |

Workbook sheets: `Каталог` (priced books), `нема пропозицій` (no used offers found), `перевірка` (waiting
for a decision), `винятки` (kept out of pricing), `meta`. Prices are in the shop's currency, without
shipping. Column `ціна середня` is left empty because no exchange rates are fetched; column `валюта` lists
the currencies.

## Rules the program keeps

- A price is never estimated or invented: the cell equals the price visible in its screenshot. An empty
  cell with a note is preferred over a price for the wrong edition.
- Used copies only: no new, Kindle, e-book or audio offers.
- Per-domain pacing from `config.toml`; no automated captcha solving and no proxy rotation.
- Nothing is uploaded or shared on Drive without the owner's answer to a y/N question.
- Tests are offline (recorded fixtures); live tests run only with `-m live`.
- `work/`, `output/`, `batches/`, `.local/`, `.env` and browser profiles are never committed.

## Documentation

- [docs/run-guide.md](docs/run-guide.md): running the pipeline, stopping and resuming, troubleshooting
- [docs/architecture.md](docs/architecture.md): stages, caching, gates, files on disk
- [docs/stages/](docs/stages/): identification, offers and capture, upload and export (including the report folder and publish)
- [docs/sites.md](docs/sites.md): per-site search, filters and selectors
- [docs/decisions.md](docs/decisions.md): decisions and rejected alternatives
- [docs/status.md](docs/status.md) and [docs/roadmap.md](docs/roadmap.md): progress and milestones
- [docs/testing.md](docs/testing.md): test strategy and ground-truth sets
