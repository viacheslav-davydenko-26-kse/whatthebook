---
name: wtb-fix-result
description: Investigate and fix a wrong or missing WhatTheBook result — a wrong edition, author or title, two books merged or one split, a wrong or missing price, a bad screenshot, a blocked/error attempt, a failing report or export check — by tracing it through output/index.html, work/state.db and the raw pages, then fixing the cause and re-running only the affected items. Use when the owner reports a wrong row or price, an audit finds defects, or a command ends with problems or errors.
---

# /wtb-fix-result — trace, fix the cause, re-run only what changed

## Rules that shape every fix
- **Never hand-edit** `catalogue.xlsx`, `table.xlsx`, reports or `state.db` rows to make a number look
  right. Every output is rebuilt from the cache; fix the cache through a command or fix the code.
- No price is better than a wrong-edition price. When unsure, make it an exception with a note.
- **Collect all defects first, fix them together, then re-run once**, only the affected (book, site)
  attempts. Never delete a stage wholesale (`Store.invalidate`) without the owner's OK. Don't retry
  books whose result was a genuine `none` (no offer).

## 1. Locate the item

- `batches/<batch>/index.html`: one card per book → photo → identification → each site's attempt (status,
  price, screenshot, raw pages). The quickest overview.
- Book IDs: batch IDs are `B###`/`P###` (in the gate and proof sheets and the report); cache keys are
  12-hex hashes (photo sha256 prefix / book id). Map them via the gate sheet or the `batch` row.
- The cache (read-only queries are fine):

```bash
sqlite3 work/state.db "select stage,status,count(*) from results group by 1,2"
sqlite3 work/state.db "select item_id,stage,status,updated_at,substr(data,1,400) from results where item_id='<id>'"
sqlite3 work/state.db "select item_id,status from results where stage like 'offers:%' and status in ('blocked','error')"
```

  Stages: `ingest`, `lens-en`, `review`, `batch`, `books`, `gate`, `offers:<site>` (one `SiteAttempt`
  per book × site: `ok`/`none`/`exception`/`blocked`/`error`), `verdict:<site>`, `proof`, `drive`,
  `publish`, `publish-drive`. Models: `src/whatthebook/models.py`, `docs/data-model.md`.
- Raw evidence: `work/raw/lens/<photo_id>_en_all.*`, `work/raw/biblio/`,
  `work/raw/offers/<book_id>/<site>_{search,item,error}.html`; screenshots under
  `batches/<batch>/2-capture/screens/` (`rejected/`, `unused/`). Logs: `batches/<batch>/logs/`. Books in no
  batch use the old places under `output/`.

## 2. Decide what kind of fix

| Symptom | Fix |
|---|---|
| Identification wrong for one book (author/title/edition/language) | Owner's decision: `override` in the gate sheet (`batches/<batch>/1-identify/review.xlsx`), then `! uv run wtb confirm identify <batch>`. Offers for a changed book are redone; the capture gate goes `stale`. |
| Two different books merged, or one book split | Usually code (`stages/resolve.py` grouping). Add an offline test with the case, fix, `uv run wtb identify <batch> --offline` to rebuild without Lens. Owner re-confirms gate 2.1. |
| One price is wrong (wrong edition, new not used, not the offered price) | `uv run wtb offers-exception <book_id> <site> --reason "..."` — or the owner marks `✗ reason` in the proof sheet. Then rerun capture: the next site is tried. |
| Same defect on many attempts (selector, cleaner, filter) | Code fix in `sites/<site>.py` or `sites/base.py` (`/wtb-site-change`), then re-run just those: `uv run wtb offers --book <id> --sites <site> --redo` per affected book (with the owner's OK, stating the count). |
| `blocked` / `error` attempts | Not final: a plain rerun of `wtb capture <batch>` (or `wtb offers`) retries only them. Read `<site>_error.html` first if errors repeat. |
| Screenshot shows a popup, missing outline, cover hidden | Cleaner/highlight logic in `sites/base.py` (`clean_page`, `highlight_price`) or the site module; recapture only those attempts. |
| `report` / `report-check` / `export` says N problems | Read the listed items; usually a missing or moved screenshot (`wtb offers-report`, then recapture that book) or a missing upload. Never edit the workbook. |
| Gate shows `stale` | Something it confirmed changed; this is expected after a fix. The owner confirms again. |

## 3. Verify the fix
- `uv run pytest` (offline) green, with a new test for any code fix (record the raw page as a fixture).
- Look at the recaptured screenshots yourself (same checks as the visual audit in `.claude/skills/verify/SKILL.md` Step 3).
- Rebuild offline outputs: `uv run wtb offers-report --batch <batch>`, and `wtb report <batch>` if the batch had one.

## 4. Report
What was wrong, the cause, what changed (code / cache command), how many attempts were re-run, the
before → after values, and which gate the owner must re-confirm. Record owner decisions in
`docs/decisions.md` and new gotchas in `docs/sites.md` / `docs/stages/*.md`.
