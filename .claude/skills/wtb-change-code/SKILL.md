---
name: wtb-change-code
description: The working loop for any WhatTheBook code change — a feature, a fix, a refactor — so the cache, resumability, gates and offline tests keep working; covers stage versions, crash-safe writes, tests with recorded fixtures, docs to update and committing. Use before editing anything under src/whatthebook/ or tests/.
---

# /wtb-change-code — change code without breaking the pipeline

## Before editing
- Read the doc for the area (`docs/architecture.md` index → `docs/stages/*.md`, `docs/sites.md`) and
  `docs/decisions.md`: many "obvious" alternatives were rejected by the owner there. If the change
  contradicts a recorded decision or the plan, stop and ask.
- Check `git status`: don't mix your change with uncommitted work you didn't make.

## Invariants to keep
- **Stages are plain functions over models + `Store`** (`store.py`); the CLI (`cli.py`,
  `cli_batch.py`) only wires them. Put logic in `stages/` or `sites/`, not in the CLI.
- **Cache semantics.** Results are keyed `(item_id, stage, version)` and committed per item. Final
  statuses are skipped on rerun (`ok`, `none`, `exception`); `blocked`/`error`/`failed` retry. If you
  change what a stage produces so old cached results are wrong, bump that stage's version *only with
  the owner's OK*: it re-runs every item live (hours). Prefer targeted `--redo` on affected items.
- **Crash-safe files:** write outputs through `fsutil.atomic_path` (temp + rename).
- **Gates:** anything that changes a confirmed book or price must make the gate `stale` via its
  fingerprint (`stages/batch.py`), never silently pass.
- **IDs:** `P###`/`B###` are assigned at gate 2.1 and never renumbered.
- **Batch files go through `layout.BatchPaths`** (`batches/<batch>/…`). Never write a batch's file into
  `output/`, `work/` (cache only) or a hand-built path; a new kind of batch file gets a property there and a
  line in the batch README (`layout.readme`).
- **No network in default tests.** Live tests carry `@pytest.mark.live` and run only with `-m live`.
- **No paid API calls**, no new accounts, no Drive writes without asking.

## Loop
1. Write or extend an offline test first (`tests/test_*_offline.py`), using recorded pages from
   `work/raw/` copied into `tests/fixtures/` or small synthetic inputs. Use `WTB_WORK_DIR=<scratch>` for
   anything that writes a cache.
2. Implement. Keep it small; match the surrounding style.
3. `uv run pytest` — all green (offline, ~15 s+).
4. If the change touches live behaviour, do the smallest live check on 1–2 items (tell the owner first)
   and look at the result yourself.
5. Rebuild offline outputs that depend on it (`wtb offers-report --batch B`, `wtb index --batch B`,
   `wtb report <batch>`)
   and check they still say 0 problems.
6. Update docs in the same change: the matching `docs/stages/*.md` / `docs/sites.md` /
   `docs/run-guide.md` (if a command or option changed) / `CLAUDE.md` commands block (keep it short) /
   `docs/decisions.md` for owner decisions.
7. Commit with the `commit` skill (Conventional Commits, scope = stage or area, e.g.
   `fix(resolve): …`, `feat(report): …`). Never stage `.local/`, `.env`, `work/`, `output/`, `batches/`,
   browser profiles. A milestone is only done after `/verify M<n>`.
