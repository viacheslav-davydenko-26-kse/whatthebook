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

## 8 export (Excel)
- openpyxl, not pandas: pandas cannot write per-cell hyperlinks and number formats.
- Layout, headers and number formats are described in [../data-model.md](../data-model.md#workbook-layout-export).
- Prices are numeric cells with a currency number format and a hyperlink. The value is `Screenshot.visible_price`.
- **Average (H): not computed** (owner, 2026-11-27). The header stays and the cells are empty; no exchange rates are fetched. To make it easy by hand: E–G hold plain numbers in the site's currency, column I `валюта` names the currencies, and the `meta` sheet says how to average (`=AVERAGE(E2:G2)` for a one-currency row; convert first for a mixed row). In the M4 data 53 of 62 priced rows have one currency.
- Column widths are copied from the reference workbook (A≈12, B≈54, C≈14, D≈9, E–H≈14–17). Headers are frozen.
- If links still point at local files (upload not done yet), they are `file://` links and the `meta` sheet says so.
- Golden-file tests compare values, formats and hyperlinks. See [../testing.md](../testing.md).
