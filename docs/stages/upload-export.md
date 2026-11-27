# Upload and export stages (7–8)

## 7 upload (Google Drive)
- **Auth.** Installed-app OAuth as the owner, with the scope `https://www.googleapis.com/auth/drive.file`. The app can only see the files it creates.
  - The client JSON path comes from `.env` (`WTB_DRIVE_CLIENT_SECRETS`).
  - The token is stored in `~/.config/whatthebook/token.json`.
- **No service account.** Service accounts created after 2025-04-15 have no storage quota and can only write to Shared Drives, which need Workspace.
- **Folder.** The app creates (or reuses, by ID stored in `work/state.db`) a folder named in config, e.g. `WhatTheBook screenshots`, owned by the owner.
- **Idempotent.** Uploads are keyed by the screenshot's sha256, so re-runs don't duplicate files.
- **Sharing.** Every uploaded file is set to "anyone with the link can view" so the workbook links open for any recipient.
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
