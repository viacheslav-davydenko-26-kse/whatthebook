# M9: online publish

**Done 2026-11-27.** Verified with `/verify M9` on the real cache and Drive (batch `test-11-27-75`).

## Goal
User story 4 (owner, 2026-11-27): after gate `report`, the same catalogue online. The screenshots and a
workbook whose price links open them on Google Drive go next to each other in the shared folder. The workbook
upload asks every time (decisions.md, M7–M9).

## What was built
- `stages/publish.py` and `wtb publish BATCH` (`cli_batch.py`):
  1. needs gate `report` for the current content; the newest report folder must pass `check_report`;
  2. uploads the report's screenshots through stage 7 (sha-keyed: bytes already on Drive are not uploaded
     again; the cached M5 consents for upload and link sharing apply);
  3. writes `table-online.xlsx` into the report folder: `table.xlsx` with every price link replaced by the
     Drive link of that screenshot's sha256, and the `meta` row `посилання` by the Drive sentence;
  4. checks it before anything leaves the machine: every price link = the shared Drive file of its manifest
     screenshot (`work/state.db`); every file ID is in the Drive listing with that sha256; the workbook differs
     from `table.xlsx` only in link targets (values, number formats, fonts, link presence, widths, panes);
  5. lists it in `manifest.json` (`online`) and rebuilds the zip, so the folder, the zip and `check_report`
     agree;
  6. asks, then uploads it as `<report name>_table-online.xlsx` into the screenshots folder and reads the
     sha256 back from the listing. Never overwrites another file with that name (`-<sha8>`); the same bytes
     already there are adopted without a question. Its sharing is not changed;
  7. opens N (default 5) random links with no Google session, reads their permission, then records stage
     `publish`. `wtb status` shows `publish done / stale / pending`.
- `export.DRIVE_NOTE`: one sentence shared by `wtb export` and the online workbook.
- `check_report` accepts `table-online.xlsx` only when the manifest lists it with the same sha256.
- Tests: `tests/test_publish_offline.py`, 7 tests with a fake rclone Drive: refuses without gate `report`;
  full publish (links = Drive IDs of the two screenshots, `diff_tables` empty, sha256 read back, workbook not
  shared, links opened, folder check and zip hold the file, record and status); a re-run uploads nothing and
  asks nothing; `n` uploads and records nothing; a swapped link and a changed year are both caught and a
  tampered file fails `check_report`; the listing check catches a Drive sha256 mismatch and a name clash gets
  `-<sha8>`; a rebuilt report makes publish stale until it runs again.

## Results (batch `test-11-27-75`, real cache and Drive)

| Check | Measured |
|---|---|
| owner approval | asked in this session; the owner answered "Yes, upload it" (2026-11-27, about 13:08 UTC) |
| dry run first (`n` to the question) | screenshots 161 in the report, 161 already on Drive, 0 to upload; online check 0 problems; nothing uploaded |
| `wtb publish test-11-27-75` (log `output/logs/publish-test-11-27-75.log`) | 161 price links, each = the shared Drive file of its screenshot's sha256 (from `work/state.db`); 161 files in the Drive listing with that sha256; 0 problems; uploaded `test-11-27-75_2026-11-27_table-online.xlsx` (Drive ID `13FLkDBD9q2K2VcB-cCtCfmlsw3E_HceC`) into `WhatTheBook screenshots 2026-11-27` |
| sha256 read back | listing = local `c6ab7115…`; also downloaded with `rclone cat`: `c6ab711599aec6ec…3b00eb` = local |
| links opened with no Google session | by the command: 5/5 HTTP 200 on drive.google.com, "anyone" permission true; separately, 5 random price cells of `table-online.xlsx` (seed 9): 5/5 HTTP 200, and each page's title names that cell's own screenshot |
| local vs online workbook | `diff_tables`: 0 differences other than link targets and the `посилання` row; the 161 (value, link) pairs equal the M5 `output/catalogue.xlsx` exactly |
| report folder after publish | zip rebuilt (323.7 MB) and extracted elsewhere: `wtb report-check` 0 problems (311 files, 477 page links, 161 workbook links); `wtb confirm report`: still confirmed (11:49 UTC) |
| offline suite | 87 passed (7 new) |

## Notes
- The zip's sha256 changed (it now holds `table-online.xlsx`); gate `report` depends on the content
  fingerprint, not the zip bytes, so it stays confirmed. The publish record holds the new zip sha256.
- The workbook on Drive is not shared by link; it opens for whoever can open the shared folder. Sharing it
  by link would be a sharing change and needs the owner's approval first.
- A rebuilt report gets a new `table-online.xlsx` (openpyxl stamps the save time), so publishing it again asks
  and uploads it as `…-<sha8>.xlsx` next to the earlier one.

## Revised layout (owner, 2026-11-27, after M9)
The owner asked for one Drive folder per batch instead of the shared screenshots folder:
`<shared folder>/<batch>/screenshots/B###/*.jpg` and `<batch>/table-online.xlsx`. `stages/publish.py` was
reworked for it (details in stages/upload-export.md): the batch folder is found or created in the root, the
report's screenshots are uploaded into it in the report's own layout (sha256 read back, never overwrite,
shared by link), the workbook links to those files and goes into the same folder. It no longer uses stage 7's
sha-keyed cache or its consent: every run that uploads or shares asks first. Folder name = the report name (`{report}` = `<batch>_<YYYY-MM-DD>`, owner's example). Sharing: the batch folder
is shared by link in one call (owner, 2026-11-27, after per-file sharing proved slow); `[publish] share =
"files"` is the per-file fallback.

Test run (owner's request): `wtb publish test-11-27-75` into `test-11-27-75_2026-11-27/` (log
`output/logs/publish-test-11-27-75-folder.log`). It started before folder sharing existed, so it shared per
file: upload of 161 screenshots about 11 min, sharing about 70 min (about 25 s per `rclone link`, Drive
throttles rclone's shared client). Results: 161 price links = the batch-folder file of each screenshot, all
in the listing with their sha256; 0 problems; `table-online.xlsx` uploaded (ID `11FMviHGVG_DiNk0mgJwHT5nQk5JoQnLB`),
sha256 `a636808c…` read back from the listing and with `rclone cat`; 5/5 links opened by the command, and 5/5
more (seed 11) each open their own screenshot with no session; `wtb report-check` 0 problems. The first M9
copy in the M5 folder stays. Folder sharing itself has not run on real Drive yet: the first new batch is its
live test.

- Tests: `tests/test_publish_offline.py` now 11 tests with a fake rclone tree: refuses without gate `report`;
  creates one root folder named after the report with `screenshots/B001/…` and `table-online.xlsx`, links =
  those file IDs, one sharing call on the folder, stage 7 untouched; re-run uploads and asks nothing; `n` to the Drive
  question changes nothing; `n` to the workbook keeps it local and the next run asks only that; another file
  at the same path is kept and the new one gets `-<sha8>`; a failed folder share resumes without re-uploading; mode `files` shares each screenshot only and resumes; the
  checks catch a swapped link, a changed cell and a Drive sha256 mismatch; a rebuilt report goes stale;
  folder names (`{report}`, `{batch}`, `{date}`). Offline suite 91 passed.
- Read-only check with the real rclone remote: `lsjson -R` entries have `Path`, `ID`, `Hashes`; a missing
  batch folder lists as empty; no folder `test-11-27-75` exists in the root. Nothing was uploaded.

## Open
- rclone's shared Google client ID is being retired during 2026 (fallbacks in stages/upload-export.md).
