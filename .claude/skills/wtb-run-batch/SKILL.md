---
name: wtb-run-batch
description: Take a WhatTheBook batch (a folder of book photos in batches/<batch>/photos/) through the full flow — identify, gate 2.1, capture prices and screenshots, gate 2.2, report folder, report gate, Drive publish — running the live steps, checking each output, and handing the gates to the owner. Use when the owner adds new photos, says "run batch X", "continue X", "price these books", or `wtb status` shows a next command to run.
---

# /wtb-run-batch — one batch, end to end

The full operator manual is `docs/run-guide.md` §2; this is the agent's checklist on top of it.
Run `/wtb-start` first if you have no context.

## 0. Where is the batch?

```bash
uv run wtb batch list
uv run wtb status <batch>        # prints gates and the exact next command
```

New photos: the owner puts them in `batches/<batch>/photos/` (name: letters, digits, `.`, `_`, `-`), or
`uv run wtb batch adopt <batch> --from <dir>` copies an existing folder. Everything of the batch then lives
in `batches/<batch>/` (its `README.md` maps it). A batch still in the old layout (`inbox/<batch>/`) needs
`uv run wtb batch migrate` first (`--dry-run` to preview; never while another `wtb` runs). Everything already cached is
reused (same photo = same sha256 = no new Lens query, no new shop visit).

## Steps

| Step | Who | Command | Check before moving on |
|---|---|---|---|
| 1 identify | you (live: Lens) | `uv run wtb identify <batch>` | `batches/<batch>/logs/lens.log` tail: no `failed`/`blocked` left (rerun retries them); gate sheet `batches/<batch>/1-identify/review.xlsx` exists, one row per book |
| 2 gate 2.1 | **owner** | owner fills `action` on every row, then `! uv run wtb confirm identify <batch>` | `wtb status` → identify `done` |
| 3 capture | you (live: 5 shops in parallel) | `uv run wtb capture <batch>` | log `summary:` line; `batches/<batch>/2-capture/summary.json` `blocked_or_error` empty (else rerun: only those retry); proof sheet `batches/<batch>/2-capture/proof.xlsx` built |
| 4 gate 2.2 | **owner** | owner fills `Ваш висновок` (`✓ так` / `✗ reason`) for every row, then `! uv run wtb confirm capture <batch>` | a ✗ makes that price an exception; rerun `capture` (tries the next site), new proof rows, confirm again |
| 5 report | you (offline, seconds) | `uv run wtb report <batch>` | must print **0 problems**; `batches/<batch>/3-report/<batch>_<date>/` and `.zip` exist |
| 6 report gate | **owner** | owner opens `index.html` + `table.xlsx`, then `! uv run wtb confirm report <batch>` | `wtb status` → report `done` |
| 7 publish | **owner answers the prompts** | `! uv run wtb publish <batch>` | asks before creating/uploading/sharing on Drive; ends with sha256 read back equal and 5 links opening with no session |

Before running step 7 in any form, get an explicit yes in this session (CLAUDE.md: uploads and sharing
need approval). Prefer the owner running it with `!` so they answer the prompts themselves.

## Running live steps (1 and 3)

- They open a **visible** Chromium and take long: Lens 25–45 s per new photo; shops 8–15 s per
  request, 5 shops in parallel. Estimate before starting (photos × ~35 s; books × sites) and tell the
  owner. Run in the background (`run_in_background`) and wait for the notification; do not poll in a
  tight loop. Logs: `batches/<batch>/logs/<command>.log`.
- **Captcha:** the run pauses and notifies the desktop; tell the owner to solve it in the window. Never
  automate it. After 2 missed captchas that site stops; rerun later.
- **Closed browser / kill / crash:** rerun the same command. Cached items are never redone.
- Partial reruns: `uv run wtb capture <batch> --sites ebay,amazon`. `--redo` ignores the cache — only
  with the owner's OK, and say how many attempts it touches.

## After capture, before handing over gate 2.2

Audit once, fix together (owner's rule). Open `batches/<batch>/index.html` and contact sheets
(`uv run wtb qa sample --batch <batch>`). For each screenshot: right site, **same edition** as the row (ISBN /
publisher / cover / format), outlined price = recorded price, used condition, nothing covering the
content. Collect every defect first, then use `/wtb-fix-result` for all of them in one pass.

## Report back

Per step: what ran, the counts (books, priced / no offers / exceptions, prices per site, captchas,
blocked), where the files are, and the exact command the owner runs next. Finish with `/wtb-handoff`
if the session ends.
