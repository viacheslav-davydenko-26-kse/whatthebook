# M5: Drive upload and export (2026-11-27)

**Method:** stage 7 `wtb upload` copies the priced screenshots into a subfolder of the Drive folder shared with the owner, through the rclone remote `wtb` (Google Cloud is off for the owner's organisation, so there is no own OAuth client). Each file gets "anyone with the link can view". Stage 8 `wtb export` writes `output/catalogue.xlsx` in the reference workbook's layout and re-opens it to check every price cell. Free; no paid API.

**Owner approvals (2026-11-27, in session):** "Test file, then all 161". The owner approved the first upload and the sharing of each file, with one test file first. The shared folder's own sharing was not touched. The CLI caches both answers in `work/state.db` (stage `consent`).

## Result
| Measure | Value |
|---|---|
| Drive subfolder | `WhatTheBook screenshots 2026-11-27` (created by the app inside the shared folder) |
| Screenshots uploaded | 161/161, the priced ones only; 161 files in the folder, no duplicates; Drive's sha256 = the local file's for every file |
| Shared "anyone with the link can view" | 161/161 |
| Links opened with no Google session | 6/6 random (1 test file + 5): HTTP 200 on drive.google.com, permission `anyone/reader` read back through rclone |
| Workbook | `output/catalogue.xlsx`: `Каталог` 62, `нема пропозицій` 7, `перевірка` 0, `винятки` 4, `meta` |
| Price cells | 161: numeric, currency format (USD 149, GBP 9, EUR 3), each a link to its own Drive file (161 distinct), value = `visible_price` |
| `ціна середня` (H) | empty in every row (owner, 2026-11-27) |
| `валюта` (I) | matches E–G in every row (`USD`, or each price's code in column order, e.g. `USD, USD, GBP`) |
| `wtb export` re-check | 0 problems |
| Offline tests | 56 passed (new: fake-rclone upload tests, golden workbook `tests/fixtures/export_golden.json`) |

The two price exceptions from M4 appear as notes (`ціну AbeBooks відхилено: інше видання`, `ціну eBay відхилено: інше видання`). The 4 identification exceptions are on `винятки`, with fixed Ukrainian notes.

## Found during M5
| Problem | Fix |
|---|---|
| Drive throttles rclone's shared client: the upload ran at about 4 s per file, and `rclone link` also took about 4 s per file (about 40 min in all for 161 files). The 600 s subprocess limit killed the first copy at 150 files | copies now have no time limit; the rerun adopted the 150 files already in Drive (same name and sha256) and uploaded the remaining 10. Nothing was duplicated |
| A recapture with the same file name would overwrite a Drive file that a workbook already links to | a different file with the same name is uploaded as `<name>-<sha8>.jpg`; files are keyed by sha256 |

## Open
- rclone's shared Google client ID is being retired during 2026. If uploads stop, use the fallbacks in [../stages/upload-export.md](../stages/upload-export.md). The files and links already made keep working.
- A future re-run after a recapture uploads only the changed files, then `wtb export` relinks.
