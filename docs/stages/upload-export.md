# Upload and export stages (7–8)

## 7 upload (Google Drive)
- **Target (owner, 2026-11-27):** a Drive folder **shared with the owner** by someone else, not one the app creates. Its ID comes from `.env` (`WTB_DRIVE_FOLDER_ID`). The owner has full edit rights on it (confirmed 2026-11-27). Screenshots go into a subfolder there (name in config, e.g. `WhatTheBook screenshots <date>`), created once and reused by the ID stored in `work/state.db`.
- **Auth.** Installed-app OAuth as the owner (Desktop client in the owner's own Google Cloud project, consent screen in Testing mode with the owner as test user). Scope: `drive.file` lets the app see only files it created **or that the user picked for it**, so it cannot write into a folder someone else created on its own. Two ways, decided at the start of M5:
  - full `https://www.googleapis.com/auth/drive` scope: simplest; the code still touches only the configured folder. In Testing mode the login is repeated about weekly;
  - keep `drive.file` and grant the shared folder once through the Google Picker (a small local page where the owner picks the folder): narrower, more setup.
  - The first M5 step is a one-file test upload (after the owner's approval) to confirm the chosen way works with that folder.
  - The client JSON path comes from `.env` (`WTB_DRIVE_CLIENT_SECRETS`).
  - The token is stored in `~/.config/whatthebook/token.json`.
- **No service account.** Service accounts created after 2025-04-15 have no storage quota and can only write to Shared Drives, which need Workspace.
- **Someone else's My Drive (confirmed 2026-11-27), not a Shared Drive.** The uploaded files are owned by our owner and use the owner's storage quota (161 JPEGs, a few tens of MB). Calls still pass `supportsAllDrives=true`, which is harmless.
- **Idempotent.** Uploads are keyed by the screenshot's sha256, so re-runs don't duplicate files.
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
