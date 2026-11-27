# M7: batches and confirmation gates

**Done 2026-11-27.** Verified with `/verify M7` on the real cache.

## Goal
User stories 1 and 2 (owner, 2026-11-27): photos go into one fixed inbox folder per batch, and two
confirmation gates are added. Identification is confirmed before any price search, and the proof sheet is
confirmed before the report. Built on top of the existing stages, which were not rewritten.

## What was built
- `inbox/<batch>/` (config `[paths] inbox_dir`, git-ignored). `wtb batch adopt NAME --from DIR` copies a
  photo folder in. Photo IDs are the sha256 of the bytes, so every cached result is reused.
- `wtb identify BATCH` runs stages 0–4. Chromium opens only if some photo has no cached Lens result. It
  writes the gate sheet `work/batches/BATCH/review.xlsx`, with **every** book and a help sheet.
- `wtb confirm identify BATCH` is gate 2.1. It refuses while a row has no action or a book has no row,
  shows the split and asks y/N. On yes it records the gate and assigns `P###` / `B###` IDs.
  - An `accept` on an `auto`/`auto_flagged` row is a confirmation only: no review decision is cached, so the
    status and the note "видання не підтверджено" are kept.
  - A row equal to the cached decision is not rewritten.
- `wtb capture BATCH` needs a fresh gate 2.1. It runs stages 5–6 and the offers report, then writes the proof
  sheet `output/offers/proof-BATCH.xlsx`.
- `wtb confirm capture BATCH` is gate 2.2. It needs a verdict for every price, and an accepted verdict that
  matches the offer for every price in use. It refuses while sites are blocked or failed, unless
  `--allow-pending` is passed. It asks y/N.
- `wtb status BATCH` and `wtb batch list`.
- Gates store a fingerprint of what was confirmed. A later change makes the gate `stale`, and the next step
  refuses until the owner confirms again. Nothing is deleted.
- With no terminal to answer from, a gate prompt says so and records nothing.

## Fixed on the way (found while planning)
- `accept` on an `auto_flagged` book in the old review flow changed its status to `accepted`, which removed
  the edition note. The gate sheet no longer stores such accepts.
- With more than one batch, `offers-report` would have moved another batch's priced screenshots to
  `unused/`, and two batches could produce the same screenshot name. The live set and the slugs now come
  from every known book (`batch.known_books`).

## Results (batch `test-11-27-75`, the 75 M3 photos, real cache)

| Check | Measured |
|---|---|
| identify | 75 of 75 photos cached, 0 to query, browser not opened (`output/logs/lens.log`) |
| gate sheet | 73 rows: 69 `accept` (67 proposed, 2 M3 accepts) + 4 `exception` (M3); 0 to decide |
| confirm identify | 0 new or changed, 6 unchanged, 67 confirmed as proposed; 69 priced (auto 2, auto_flagged 65, accepted 2), 4 exceptions, 0 rejected = M3; IDs P001–P075, B001–B073 |
| review rows in `state.db` | 6, every `updated_at` equal to the 2026-11-26 values |
| capture | "nothing to do: every book is complete in the cache"; 161 prices; attempts ok 161, none 108, exception 2 |
| proof sheet | 161 rows, 161 links followed back, 0 wrong, 0 to look at, 0 empty verdicts |
| confirm capture | 161 accepted, 0 rejected; 161 prices for 62 books |
| catalogue rebuilt (`wtb export --out` scratch) | equal to `output/catalogue.xlsx` (M5): 770 cells outside `meta`, values, formats and links, 0 differences; check 0 problems |
| offline suite | 72 passed (10 new in `tests/test_batch_offline.py`) |

The owner answered both gates (2026-11-27 11:12 and 11:16 UTC). The first try ran as a `!` command with no
terminal, so the prompt aborted with nothing recorded. The prompt now explains this, and the owner answered
with `echo y |`.

Note: `confirm capture` re-imports the proof sheet, so every verdict's `decided_at` is renewed. The values
are unchanged, and the gate fingerprint ignores the time.

## Open
- Gate sheets and proof sheets live in `work/` and `output/`. M8 puts the confirmed results into the report
  folder.
- Legacy commands (`wtb run`, `review import`, `offers`, `export`) still work. They read `_all`, which
  `wtb capture` sets to the active batch.
