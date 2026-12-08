---
name: wtb-start
description: Get oriented in WhatTheBook from zero context — what the project is, the owner's rules and preferences, where every file and result lives, and how to find out the real current state (batches, gates, open items) before doing anything. Use at the start of every session, after a context reset or summary, when handed this repo by another agent, or when unsure what to do next.
---

# /wtb-start — orient yourself before touching anything

WhatTheBook turns a folder of photos of physical books into a priced catalogue: author, title, year,
quantity and up to 3 **used-copy** prices (AbeBooks, Amazon, eBay, World of Books, ThriftBooks), each
price linked to a screenshot that shows it. Local, resumable Python batch job (`uv`, typer CLI `wtb`,
SeleniumBase Chromium, SQLite cache). The owner talks English; workbook headers are Ukrainian.

## 1. Read, in this order (stop when you have enough for the task)

1. `CLAUDE.md` — commands, **hard rules**, docs index. Non-negotiable.
2. `docs/status.md` — milestone history, owner's open items, "Next step". It can lag behind reality:
   always confirm with step 2 below.
3. `docs/run-guide.md` — the operator manual (batch flow, stages, resume, captchas, troubleshooting).
4. Only for the area you will change: `docs/architecture.md` (stages, cache, package layout, files on
   disk), `docs/decisions.md` (owner's answers and rejected alternatives — **read before changing an
   approach**), `docs/stages/*.md`, `docs/sites.md`, `docs/data-model.md`, `docs/testing.md`.
5. `docs/milestones-1-2-conclusion.md` — the failure modes found so far (wrong editions, optimistic
   scores, silent fallbacks). Read once before any identification or offers work.

## 2. Find the real current state (read-only, offline, seconds)

```bash
git log --oneline | head -15          # what changed last (often newer than docs/status.md)
git status --short                     # uncommitted work from a previous session?
uv run wtb batch list                  # every registered batch
uv run wtb status <batch>              # per batch: gates done/stale/pending + the next command
ls batches/ batches/*/3-report/        # batch folders and their reports; logs in batches/<batch>/logs/
cat batches/<batch>/README.md          # the batch's folder map and where it stands
```

`wtb status` is the source of truth for where a batch stands. If `docs/status.md` disagrees with it or
with `git log`, trust the code/cache and update `docs/status.md` at the end of the session
(`/wtb-handoff`).

## 3. Owner rules and preferences (also in CLAUDE.md; these come from earlier sessions)

- **Ask first** (a clear yes in *this* session): any paid API call (the Claude adapter too), creating
  accounts, Drive uploads, any change to Drive sharing. `wtb upload` / `wtb publish` ask on the terminal;
  the owner answers, not you.
- **Free methods first.** Manual work (solving captchas, reviewing matches) counts as free and is
  preferred to spending. Propose a paid option only after a free one fails a measured bar, with a cost.
- **Prices:** never fabricate or estimate; the cell equals the price visible in its screenshot; an
  empty cell with a note beats a wrong-edition price. Used copies only, no Kindle/e-book/audio.
- **Rows:** different language, translation, edition or volume = different book. Never merge.
- **Captchas:** a human solves them in the visible browser. No solvers, no proxies, keep the pacing in
  `config.toml`.
- **Long live runs annoy the owner.** Audit everything once, fix all defects together, re-run only the
  affected attempts. Never wipe cached results wholesale. Don't re-run books that simply had no price.
  Before any live re-run, say how many attempts it touches and roughly how long; ask if it is large.
- **Gates are the owner's decisions.** Never fill a gate sheet's `action` or a proof sheet's
  `Ваш висновок` yourself, and never answer `y` to `wtb confirm …` for them. Prepare, explain, and let
  them run `! uv run wtb confirm <gate> <batch>`.
- Keep status messages short; don't repeat yourself while a background run goes.
- **Never commit** `.local/`, `.env`, tokens, `.browser-profile*/`, `work/`, `output/`, `batches/`
  (and the pre-2026-12-08 `inbox/`, `reports/`). Commits go through the `commit` skill (Conventional Commits).

## 4. Where things are

| Path | What |
|---|---|
| `src/whatthebook/cli.py`, `cli_batch.py` | `wtb` commands (single stages; batch flow + gates) |
| `src/whatthebook/stages/` | one module per stage: ingest, lens, candidates, resolve, review, offers, capture, proof, upload, export, batch, report, publish, index |
| `src/whatthebook/sites/` | one module per shop + `base.py` (price parsing, used/edition checks, page cleaning, screenshot checks) |
| `src/whatthebook/biblio/` | Open Library / Google Books clients (cached HTTP) |
| `src/whatthebook/layout.py` | `BatchPaths`: every path of a batch folder — use it, never build batch paths by hand |
| `src/whatthebook/store.py` | SQLite cache `work/state.db`, table `results(item_id, stage, version, status, data, updated_at)` |
| `config.toml` | sites, pacing, thresholds, Drive remote/folder names (committed) |
| `.env` | secrets (never print or commit) |
| `batches/<batch>/` | **everything of one batch**: `README.md` (map + status), `index.html`, `photos/`, `1-identify/review.xlsx` (gate 2.1), `2-capture/proof.xlsx` (gate 2.2) + `screens/` `rejected/` `unused/` + csv reports, `3-report/<batch>_<date>/` + `.zip` (the deliverable), `logs/` |
| `work/` | the shared cache: `state.db`, `norm/`, `raw/` (Lens, biblio, shop HTML); never opened by hand |
| `output/` | only the pre-batch single-stage commands (books in no batch) and spikes |
| `.local/` | owner's source material (notes, sample photos, reference workbook); private |
| `tests/` | offline suite + ground truth (`groundtruth*.yaml`) + fixtures |
| `.claude/skills/` | `wtb-*` workflow skills, `verify` (milestone check) |

## 5. Pick the skill for the task

| Task | Skill |
|---|---|
| Take a batch of photos through identify → capture → report → publish | `/wtb-run-batch` |
| A price, edition, grouping or screenshot is wrong; a run failed or was blocked | `/wtb-fix-result` |
| A shop changed its page, blocks, or returns nothing; changing a site module | `/wtb-site-change` |
| Any code change (feature or fix) | `/wtb-change-code` |
| Declaring a milestone done | `/verify M<n>` |
| Ending a session or before context runs out | `/wtb-handoff` |

Then tell the owner in 2–4 lines what state you found and what you propose to do next.
