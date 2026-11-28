# M8: the self-contained report folder

**Done 2026-11-27.** Verified with `/verify M8` on the real cache (batch `test-11-27-75`).

## Goal
User story 3 (owner, 2026-11-27): after gate 2.2, one folder the owner can open, move, copy or zip: photos,
screenshots, a page and a workbook, with relative links only. It replaces `output/catalogue.xlsx` as the
deliverable; the M5 catalogue stays as a record (decisions.md, M7–M9).

## What was built
- `stages/report.py` and three commands in `cli_batch.py`:
  - `wtb report BATCH` (needs a fresh gate 2.2) builds `reports/<batch>_<YYYY-MM-DD>/` and the `.zip`, then
    runs the check. Offline, from the cache only; 9 s for the 75-photo batch.
  - `wtb confirm report BATCH` is gate `report`. The newest folder must be built from the current content
    (a fingerprint of both gates and the IDs, kept in `manifest.json`) and pass the check; asks y/N.
  - `wtb report-check DIR [--against CATALOGUE]` checks a folder at any path, e.g. an unzipped copy.
  - `wtb status` shows the third gate and points to `report` / `confirm report`.
- The folder: `index.html`, `table.xlsx`, `README.txt`, `manifest.json`, `photos/P###.jpg` (original bytes,
  renamed by the gate-2.1 ID; `photos/small/` thumbnails for the page), `screenshots/B###/<Title>-<Site>-<n>.jpg`.
- `table.xlsx` reuses `export.collect`/`write`, with one change: a `link_for` hook gives each price cell a
  relative link, and an optional column K `фото` holds the photo IDs. The Drive-mode `wtb export` is
  unchanged (same default link).
- `index.html`: one card per book in B### order, with photos, identification, the sheet it is on, notes, and
  for each site the price, condition, listing address (as text) and screenshot. No external request: the
  listing addresses are not links, so every `href`/`src` stays in the folder.
- The check (`check_report`) covers every `href`/`src` and workbook hyperlink: each must be relative, stay
  inside the folder and exist. It also checks the price cell → manifest screenshot → visible price chain,
  the sha256 of every file, that no file is missing from the manifest, and, with the cache, that every
  screenshot's sha256 equals the attempt's and the counts match the batch.
- Crash safety: built in `reports/.<name>.part/` and renamed in; the zip is written via `atomic_path`.
- Tests: `tests/test_report_offline.py`, 8 tests: refuses without gate 2.2; layout and relative links;
  an extracted zip at another path passes with the original deleted; the check finds absolute, outside,
  external, missing and tampered links/files; a recapture after the build is caught; table equals the
  Drive catalogue except links and K (and a changed year is reported); confirm records only on y and goes
  stale; the manifest lists every file.

## Results (batch `test-11-27-75`, real cache)

| Check | Measured |
|---|---|
| `wtb report test-11-27-75` | `reports/test-11-27-75_2026-11-27/`: 73 books (Каталог 62, нема пропозицій 7, перевірка 0, винятки 4), 75 photos, 161 screenshots; zip 323.7 MB; check 0 problems |
| zip extracted at another path (scratchpad), `wtb report-check` | 311 files sha256-checked, 477 `index.html` links, 161 workbook links, 161 price cells: **0 problems** (incl. every screenshot's sha256 = the attempt's in `work/state.db`) |
| `--against output/catalogue.xlsx` (M5 Drive catalogue) | 0 differences outside `meta`, link targets and column K |
| extracted `index.html` in headless Chromium (file://), every image forced to load | 237 images, 237 requests, all `file:`; **0 failed requests**, 0 broken images, 0 console errors |
| 5 random price links of the extracted `table.xlsx` (seed 8) | F24 Booth 14.95 USD Amazon, G38 Carsten 13.23 USD eBay, F39 Singer 20 USD Amazon, E14 Griswold 2.82 USD AbeBooks, E20 Hanley 12.21 USD AbeBooks: each opens its screenshot inside the folder, with that price outlined |
| counts | photos 75 = batch 75; screenshots 161 = price cells 161 = prices in use 161; books 73 = batch 73 |
| offline suite | 80 passed (8 new) |

Gate `report`: confirmed by the owner on 2026-11-27 at 11:49 UTC (`wtb confirm report`, re-check 0 problems).

## Open
- The zip is 324 MB, almost all of it the original photos (283 MB). If that is too big to send, the photos
  could be downscaled in the report (the originals stay in `inbox/`). Owner's choice.
- M9: `wtb publish` (the screenshots and `table-online.xlsx` on Drive).

## Revised layout (owner, 2026-11-28)
Screenshots are now flat: `screenshots/B###_<Title>-<Site>-<n>.jpg`, no per-book folders (decisions.md).
`/verify M8` again on a trial build of `test-11-27-75` from the real cache, in a scratch directory (the
existing report was not rebuilt): zip extracted at another path, check 0 problems (311 files sha256, 477 page
links, 161 workbook links, 161 price cells); 0 differences from `output/catalogue.xlsx` outside `meta`, link
targets and column K; Chromium file://: 237 images, 237 requests, 0 failed, 0 console errors; 5 random price
links (seed 8) open their screenshot with that price outlined (visual audit 5/5). Offline suite 97 passed.
The flat layout has not been published to real Drive yet.
