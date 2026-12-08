---
name: verify
description: Verify a WhatTheBook milestone (M1–M9) before it is declared done — run the mechanical checks, check the milestone's acceptance criteria from docs/roadmap.md against real outputs, visually audit screenshots, confirm docs are updated, then report and (only on pass) commit. Use at the end of every milestone, or when the user types /verify [M<n>].
---

# /verify — milestone verification for WhatTheBook

A milestone is **done only when this procedure passes**. Its purpose is to catch what the M1–M2 spikes taught us automatic numbers miss: optimistic scores, silent fallbacks, wrong editions, prices that are visible but not the cheapest, and docs that lag behind the code.

Argument: the milestone id, e.g. `/verify M3`. Without one, use the milestone marked in progress (or "next") in `docs/status.md`, and say which you picked.

## Ground rules
- **Report real numbers only.** Never tweak code, thresholds or labels during verification to make a bar pass. If a fix is needed, stop, say so, fix it as normal work, then run `/verify` again from the start.
- **A failed bar is reported, not hidden.** If any acceptance criterion fails or can't be measured, the verdict is FAIL (or BLOCKED), you stop, and you discuss with the owner (CLAUDE.md: "Stop and report when results contradict the plan").
- **No spending, no uploads, no sharing** during verification unless the milestone itself is M5 and the owner already approved that action in this session.
- Read [docs/milestones-1-2-conclusion.md](../../../docs/milestones-1-2-conclusion.md) once if you haven't this session — it lists the failure modes to look for.

## Step 1 — mechanical checks (script)

```bash
uv run python .claude/skills/verify/check.py M<n>
```

It runs the offline test suite, checks that nothing private or generated is tracked or staged (`.local/`, `.env`, tokens, credentials, `.browser-profile/`, `work/`, `output/`, `batches/`, photos), that `docs/status.md` and `docs/roadmap.md` mention the milestone, that required artifacts exist, and prints the milestone's acceptance criteria from the roadmap. Exit code 0 = mechanical checks pass. Any ✗ line is a failure to resolve before continuing.

For screenshot milestones it can build contact sheets for the visual audit:

```bash
uv run python .claude/skills/verify/check.py M<n> --contact-sheets batches/<batch>/2-capture/screens
```

Where things are: every file of a batch is in `batches/<batch>/` (since 2026-12-08; its `README.md` maps it):
`photos/`, `1-identify/review.xlsx` (gate 2.1), `2-capture/proof.xlsx` (gate 2.2) + `screens/`, `3-report/<batch>_<date>/` + `.zip`,
`logs/`. Logs and outputs of runs before that date stay in `output/logs/` and `output/`.

## Step 2 — acceptance criteria (milestone-specific)

Check every criterion in the roadmap row against **fresh outputs from this milestone's own run** (not numbers remembered from the conversation). Quote the measured value next to each criterion.

| Milestone | How to verify |
|---|---|
| **M1** identification spike | `uv run wtb eval-identify .local/assets/books_photos --offline` for `tests/groundtruth.yaml` **and** `tests/groundtruth_holdout.yaml`. Labels must be owner-confirmed (`status: confirmed`). Report work / publisher / year / high-confidence-wrong (incl. wrong edition at `auto`) / grouping / must-not-merge. If parser code changed after the held-out set was first scored, say the held-out set is now "seen". |
| **M2** screenshot spike | `checks.csv` of the official run: per-site and overall pass counts; then the **visual audit** (Step 3) — the verdict uses the audited count, not the automatic one. |
| **M3** identify all 75 | Count books and statuses (`auto` / `auto_flagged` / `pending_review`); review items ≤ 15. **Spot-check**: pick 10 random `auto`/`auto_flagged` books (print the seed), open each photo and the book row, judge author/title/language/edition yourself, report wrong ones. Check grouping on the known traps: #27+#28, #39+#40 (Mörike to review), #48≠#56, #60≠#64, #30≠#31, #61+#62. No photo missing from the output (every photo is in a book or in review). |
| **M4** offers + capture | Every filled price has a screenshot whose automatic checks all passed (incl. ISBN-on-page when the ISBN is known). Every site-attempt has a status (`ok` / `none` / `blocked` / `error`) — **none silently missing**; list blocked/error ones. Visual audit (Step 3) on a random sample of ≥ 20 screenshots (or all if fewer) plus every row priced from Amazon AOD and ThriftBooks. For 5 random prices, re-open the listing and confirm no cheaper *qualifying* used offer was visible on the first page. |
| **M5** Drive + export | Owner approved the first upload and the sharing change (quote when). Open the exported workbook with openpyxl: every price cell is numeric with a currency number format and a hyperlink to `https://drive.google.com/file/d/<id>/view`; follow 5 random links (HEAD/GET returns 200 for the shared file); column H `ціна середня` is empty (not computed, owner 2026-11-27) and column I `валюта` matches the currency of every price cell in its row; sheets `Каталог`, `нема пропозицій`, `перевірка`, `meta` exist; the cell value equals `Screenshot.visible_price`. |
| **M6** hardening | Kill a run mid-stage and rerun: completed items are not recomputed (compare `updated_at` in `work/state.db`). Offline suite green. `docs/` contains a run guide a new person could follow. |
| **M7** batches + gates | `uv run wtb status <batch>` shows both gates `done`. For the adopted batch `m3-75`: `output/logs/lens.log` has "0 to query (browser not opened)" for the identify run and `wtb capture` logged "nothing to do: every book is complete in the cache"; the gate sheet has one row per book (73) with the 6 M3 decisions pre-filled; after confirmation the statuses equal the M3 ones (69 priced, 4 exceptions) and `review` rows in `work/state.db` keep their `updated_at`; the proof sheet has 161 rows and 0 empty verdicts. `wtb export --out <scratch>` rebuilds a catalogue equal to the M5 one (values and links) outside `meta`. Offline tests cover: capture refuses without gate 2.1, a changed book or price makes a gate stale, "n" records nothing, `accept` on an `auto_flagged` row keeps its status and note. |
| **M8** report folder | Extract the zip into a scratch dir at another path and run the report check there: 0 problems (every `href`/`src` in `index.html` and every hyperlink in `table.xlsx` is relative, stays inside the folder and exists; sha256 of every screenshot equals the attempt's). Open `index.html` from the extracted copy in Chromium (file://): no failed requests. Open 5 random price links of `table.xlsx` from the extracted copy. Counts: photos = batch photos; screenshots = priced cells. `table.xlsx` equals the Drive-mode catalogue except for link targets and column K. |
| **M9** online publish | Owner approved the workbook upload in this session (quote when). `table-online.xlsx` on Drive: name next to the batch's screenshot folder, sha256 read back equal. Every price link is the Drive file of that cell's screenshot sha (all checked against `work/state.db`); 5 random links open with no session. Local and online workbooks differ only in link targets. |

## Step 3 — visual audit (any milestone that produces screenshots)

Build contact sheets (Step 1 flag) and **look at every image** in the audited set. A screenshot passes only if all are true:
1. The site is recognisable (logo/header visible).
2. The book title is visible and it is **the same edition** (ISBN, publisher, cover, format) as the row.
3. The outlined price equals the recorded price, and it is the **selected/offered** price — not a different condition, a recommendation strip, a featured offer, or a buy-box fallback.
4. Condition is used (not new, not Kindle/e-book/audio).
5. No cookie banner, popup, captcha, sign-in nag or ad covering content; other-items carousels don't show competing prices near the offer.
6. The cover is visible when the page shows one (we must not have hidden it ourselves).

List every failing image with the reason. The audited pass count is the one reported.

## Step 4 — docs and repo

- `docs/status.md`: the milestone row updated with the verified numbers and date; "Next step" points to the next milestone; open items current.
- `docs/roadmap.md`: milestone marked ✅ only on PASS.
- Spike/milestone report saved under `docs/spikes/` (or `docs/milestones/`) — numbers, files, open issues. Raw outputs stay in git-ignored `batches/<batch>/` (or `output/` for the pre-batch commands).
- New owner decisions recorded in `docs/decisions.md`; behaviour changes reflected in the matching `docs/stages/*.md` / `docs/sites.md`.
- `CLAUDE.md` still ≤ ~60 lines and its docs index lists any new doc.
- `uv run pytest` green; `git status` shows nothing private or generated (rerun `check.py`).

## Step 5 — report, then commit only on PASS

Report to the owner in this shape:

```
/verify M<n> — PASS | FAIL | BLOCKED   (date)
Criteria
  ✓/✗ <criterion> — measured: <value> (bar: <bar>)
Visual audit: <passed>/<audited> — failures: <file: reason>, ...
Mechanical: tests <n> passed · repo clean · docs updated
Files: <report path>, <output dirs>
Open issues carried forward: ...
```

- **PASS** → commit with the `commit` skill (Conventional Commits, e.g. `feat(m3): …` or `docs: …`), then tell the owner what's next.
- **FAIL / BLOCKED** → no milestone commit and no ✅; explain what failed, propose options, wait for the owner.
