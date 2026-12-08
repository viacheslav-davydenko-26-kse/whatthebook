# Upload and export stages (7–8)

## 7 upload (Google Drive)
- **Target (owner, 2026-11-27):** a Drive folder **shared with the owner** by someone else, not one the app creates. Its ID comes from `.env` (`WTB_DRIVE_FOLDER_ID`). The owner has full edit rights on it (confirmed 2026-11-27). Screenshots go into a subfolder there (name in config, e.g. `WhatTheBook screenshots <date>`), created once and reused by the ID stored in `work/state.db`.
- **Auth (revised 2026-11-27): no Google Cloud project.** The owner's account is managed by an organisation that has Google Cloud turned off ("you do not have access to Google Cloud Platform"), so our own OAuth client is impossible. Plan, in order:
  1. **rclone** (free, `sudo xbps-install -S rclone`) with its built-in OAuth client: `rclone config` → Drive remote, scope `drive` (full; `drive.file` cannot write into a folder someone else created), `root_folder_id` = `WTB_DRIVE_FOLDER_ID`. The owner signs in once in the browser; the token stays in rclone's config, outside the repo. `rclone copy` uploads (skips unchanged files), `rclone lsjson` gives each file's ID for the link, `rclone link` sets "anyone with the link can view" on a file. The upload stage calls rclone as a subprocess. Set up 2026-11-27 as remote `wtb`: the organisation allowed the sign-in, and the folder is readable. Writing is not tested yet (first M5 step). Risk: rclone warns that its shared client ID "is being retired and will stop working during 2026"; an own client ID needs a Google Cloud project, which only a personal account could create, so the Apps Script route is the fallback.
  2. If rclone is blocked: the owner uploads the screenshot folder by hand in the Drive web UI, and a short **Apps Script** (script.google.com, often allowed when Cloud is off) lists the files' names and IDs and sets link sharing; its output is imported to build the links.
  3. Last resort: ask the folder owner to also share the folder with a personal Google account and run plan 1 (or our own OAuth client) with that account.
- **No service account.** Service accounts created after 2025-04-15 have no storage quota and can only write to Shared Drives, which need Workspace.
- **Someone else's My Drive (confirmed 2026-11-27), not a Shared Drive.** The uploaded files are owned by our owner and use the owner's storage quota (161 JPEGs, a few tens of MB). Calls still pass `supportsAllDrives=true`, which is harmless.
- **Idempotent.** Uploads are keyed by the screenshot's sha256 (stored with the Drive file ID in `work/state.db`), so re-runs don't duplicate files.
- **Sharing (owner, 2026-11-27):** every uploaded file gets "anyone with the link can view", so the links open for any reader of the workbook. The files are the owner's own, so the folder owner's settings don't block it (a Workspace admin policy could). Only the uploaded files change; the shared folder's own sharing is never touched. The CLI still asks once before applying it.
- **Ask first.** Both the first upload and any sharing change require the owner's explicit confirmation. The CLI asks interactively; `--yes` is never assumed.
- **Link format:** `https://drive.google.com/file/d/<file_id>/view`, as in the reference workbook.

### As built (M5, 2026-11-27)
- `wtb upload` (`stages/upload.py`): the files are exactly the priced screenshots (E–G of `Каталог`). rclone calls: `mkdir` (subfolder, once; its name and ID cached under `drive-folder`), `lsjson --hash` (names, IDs, sha256), one `copy --files-from-raw --no-traverse` for the batch, `link` per file (creates the "anyone, reader" permission), `lsjson -M --drive-metadata-permissions read` to read a file's permissions back.
- After the copy, a file is recorded (`DriveFile`, stage `drive`, keyed by the full sha256) only if Drive's sha256 equals the local file's. A file already in Drive with the same name and bytes is adopted, so a killed upload resumes without duplicates. A recapture with the same name but other bytes is uploaded as `<name>-<sha8>.jpg`: a file a workbook already links to is never overwritten.
- Consent: the CLI asks once for the upload and once for sharing and caches the answer (stage `consent`, items `drive-upload`, `drive-share`, with the time). The owner approved both on 2026-11-27 (test file first, then all).
- After a run, `--check N` (default 5) opens N random links with no Google session (must be HTTP 200 on drive.google.com, not a sign-in redirect) and reads their permissions.
- Speed: Drive throttles rclone's shared client. The first batch (160 files, 27 MB) ran about 4 s per file; the 600 s subprocess limit killed it at 150 files, and the rerun adopted those 150 and uploaded the rest. Copies now have no time limit.

## 8 export (Excel)
- openpyxl, not pandas: pandas cannot write per-cell hyperlinks and number formats.
- Layout, headers and number formats are described in [../data-model.md](../data-model.md#workbook-layout-export).
- Prices are numeric cells with a currency number format and a hyperlink. The value is `Screenshot.visible_price`.
- **Average (H): not computed** (owner, 2026-11-27). The header stays and the cells are empty; no exchange rates are fetched. To make it easy by hand: E–G hold plain numbers in the site's currency, column I `валюта` names the currencies, and the `meta` sheet says how to average (`=AVERAGE(E2:G2)` for a one-currency row; convert first for a mixed row). In the M4 data 53 of 62 priced rows have one currency.
- Column widths are copied from the reference workbook (A≈12, B≈54, C≈14, D≈9, E–H≈14–17). Headers are frozen.
- If links still point at local files (upload not done yet), they are `file://` links and the `meta` sheet says so; `wtb export` then fails its check unless `--local-ok`.
- `wtb export` writes `output/catalogue.xlsx` and re-opens it (`check_workbook`): every price cell is a number equal to the parsed `visible_price` (which must equal the recorded price, or the export stops), has its currency's number format, and links to the Drive file with that screenshot's sha256, which must be shared; H is empty; I matches E–G; all sheets and headers are present.
- Golden-file tests compare values, formats and hyperlinks. See [../testing.md](../testing.md).

## Report folder (M8, `stages/report.py`)
- `wtb report BATCH` (needs gate 2.2) builds `batches/<batch>/3-report/<batch>_<YYYY-MM-DD>/` from the cache only, then zips it
  to `batches/<batch>/3-report/<batch>_<YYYY-MM-DD>.zip` (one top folder; JPEGs and the workbook stored, text deflated). It is built
  in `.<name>.part/` and renamed into place, so a kill never leaves a half-written report.
- `table.xlsx` is the same `collect`/`write` as `wtb export`; only each price cell's link differs
  (`screenshots/B###_<file>`, relative to the workbook) plus column K `фото` (the book's photo IDs). The `meta`
  sheet's `посилання` row explains the relative links. Rows are in B### order.
- `exception_photos/B###_P###.jpg` (owner, 2026-12-08): every book with no screenshot (sheets `нема пропозицій`,
  `винятки`, and `перевірка` rows without a price) gets its photos copied here (original bytes, one file per photo,
  all of a book's photos share its `B###` prefix), and its column K cell links to the first one. So an exception
  or a book without offers can be found and checked by hand from the table. Priced books' K cells stay plain text.
- `index.html` reuses the `output/index.html` style but shows only what the reader needs: photos (thumbnails in
  `photos/small/`, linking to the full photo), identification, each site's price next to its screenshot. Shop
  listing addresses are text, not links, so every `href`/`src` is relative and nothing loads from the internet.
- `manifest.json`: every file with its sha256; per screenshot the book, site, price column, price and URL; per
  exception photo (kind `exception_photo`) the book and photo; `counts.exception_photos`.
- `check_report` (run by `wtb report`, `wtb confirm report`, `wtb report-check DIR`): every `href`/`src` of
  `index.html` and every hyperlink of `table.xlsx` is relative, stays inside the folder and exists; every price
  cell links to its manifest screenshot and equals its visible price; column K of a book with exception photos
  links to its first one, a row with no price and no such photo is a problem; each exception photo has the
  bytes of its `photos/P###`; every manifest file's sha256 matches; no unlisted files. With the cache: every screenshot's sha256 equals the attempt's file, the photo IDs match the
  batch, and the counts match (photos = batch photos, screenshots = prices in use).
- Gate `report` (`wtb confirm report`): the newest folder of the batch must be built from the current content
  (a fingerprint of both gates and the IDs, stored in the manifest) and pass the check; the owner answers y/N.

## Online publish (`stages/publish.py`, revised 2026-11-27)
One Drive folder per published report (`<batch>_<YYYY-MM-DD>`, owner 2026-11-27), in the root of the rclone remote (the folder shared with the owner). Owner's
request after M9: the batch folder holds the screenshots and the workbook that links to them, so one batch
is one folder online, like the report folder locally.

```
<shared folder>/
  <report>/                      config [publish] folder: "{report}" (default) = <batch>_<YYYY-MM-DD>; or "{batch}", "{date}"
    screenshots/B###_<file>.jpg  the report's screenshots, same layout as the report's screenshots/
    exception_photos/B###_P###.jpg  the photos of the books with no screenshot (the report's exception_photos/)
    table-online.xlsx            table.xlsx, price links and column K photo links -> the files above
```

- `wtb publish BATCH` needs gate `report` (current) and the newest report folder passing `check_report`.
- Asking: before it creates the folder, uploads screenshots or shares them, it asks one y/N question listing
  what will happen; before it uploads the workbook it asks again. Every run; nothing is cached as consent.
  A run with nothing to change asks nothing.
- The folder: found by name in the root (two with the same name: stop), or created with `rclone mkdir
  <report>/screenshots`. Listing: `lsjson -R --hash` of `<report>/screenshots`. The listing is the truth on
  every run; stage `publish-drive`/`<batch>` caches the folder ID and each placed file (path, ID, sha256,
  shared), so a killed run resumes: files already there with the same sha256 are adopted, sharing continues
  where it stopped.
- Progress: the screenshot copy runs `rclone copy -v --stats 30s --stats-one-line` and turns its output into
  log lines (`uploaded k/N <file>`, stats with % and ETA, rclone ERROR/NOTICE lines such as Drive rate limits);
  the whole run goes to `batches/<batch>/logs/publish.log` (`upload.progress_line`, `Rclone._stream`).
- Exception photos (2026-12-08) go through exactly the same path as screenshots: listed, planned, uploaded
  (one `copy --files-from-raw` per subfolder), sha256 read back, shared through the folder (or per file in
  mode `files`), cached in `publish-drive`. A batch published before this gets them on its next publish after
  `wtb report` is rebuilt (the gate stays confirmed: its fingerprint is the content, not the files).
- Screenshots: one `copy --files-from-raw` for the new ones. A path already holding other bytes is never
  overwritten; the new file goes to `<stem>-<sha8>.jpg`. After the copy, Drive's sha256 must equal the
  manifest's.
- Sharing (owner, 2026-11-27): `[publish] share = "folder"` (default) runs one `rclone link <report>`, which gives
  the batch folder "anyone with the link can view"; every file in it inherits that, `table-online.xlsx`
  included. Recorded as `folder_shared` in `publish-drive`; afterwards the folder's permission is read back
  (`Rclone.dir_permissions`). `share = "files"` is the fallback if a Drive policy forbids sharing a folder:
  `rclone link` per screenshot, the folder and the workbook keep their sharing. Per file it is slow: in the
  first run with this layout (`test-11-27-75`, 161 files) the upload took about 11 minutes and sharing file by
  file about 70 more (each call starts rclone, finds the file by path, and Drive throttles rclone's shared
  client). The shared root folder is never touched.
- `table-online.xlsx` is a copy of the report's `table.xlsx` (openpyxl load → save) in which each price link is
  replaced by the link of its screenshot in the batch folder, and the `meta` row `посилання` by the Drive sentence
  (`export.DRIVE_NOTE`, folder `<report>/screenshots`). It is listed in `manifest.json` under `online` (file,
  sha256), so `check_report` accepts it, and the zip is rebuilt with it.
- Checks before the workbook upload (`check_online`, `check_listing`, `diff_tables`): every price cell links to
  the shared batch-folder file of its manifest screenshot; column K of a book with no screenshot links to the
  shared file of its first exception photo; every hyperlink is a Drive link; the listing has
  each file at its path with that ID and sha256; the two workbooks are equal in every cell's value, number
  format, font and link presence, column widths and frozen panes, except link targets and the `посилання` row.
- The workbook goes to `<report>/table-online.xlsx` (same never-overwrite rule: `table-online-<sha8>.xlsx`); its
  sha256 is read back from the listing. It is shared only through the folder (mode `folder`).
- Then N (default 5) random screenshot links are opened with no Google session (and, in mode `files`, each
  one's "anyone" permission is read back); a failure stops before the publish is recorded (stage `publish`/`<batch>`).
- Independent of stage 7: `wtb upload` and `output/catalogue.xlsx` keep the M5 folder
  `WhatTheBook screenshots <date>`. Batch `test-11-27-75` was published by the first M9 version into that M5
  folder (`test-11-27-75_2026-11-27_table-online.xlsx`, kept), then re-published in this layout (folder
  `test-11-27-75_2026-11-27`, 2026-11-27; screenshots shared per file, since folder sharing came after that run).
