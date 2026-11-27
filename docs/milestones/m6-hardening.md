# M6: Hardening

**Date:** 2026-11-27. **Bar (roadmap):** resume-after-kill test passes; offline suite green; run guide in docs.
Free; no live site, paid API, upload or sharing change was used.

## Results

| Criterion | Measured |
|---|---|
| Resume after kill (real data) | `wtb ingest` on the 75 real photos in a scratch cache (`WTB_WORK_DIR`), SIGKILLed after 25 photos (exit 137). Rerun: exit 0, 75/75 photos, the 25 earlier `updated_at` stamps unchanged (0 changed). Third run: 0 of 75 recomputed, 1.7 s. All 75 normalised photos open; no temporary file left. Photo ids equal the real `work/state.db` |
| Resume after kill (in the suite) | `tests/test_resume_offline.py`: the same SIGKILL test on 30 synthetic photos (stable over 3 runs, ~9 s); offers interrupted between attempts: `ok`/`none` stamps unchanged, the `blocked` attempt and the books not reached are redone, every book ends with 3 prices; a parallel run with a complete cache starts no browser; a cached Lens result needs no browser; a write killed mid-way keeps the old file |
| Offline suite | `uv run pytest`: 62 passed (56 before M6), ~14 s, no network |
| Run guide | [run-guide.md](../run-guide.md): setup, the 8 stages in order with the check after each, captchas, stopping and resuming per stage, adding photos, troubleshooting |
| No regression on the deliverable | `wtb resolve --offline`, `wtb offers-report`, `wtb export` rebuilt from the cache: 73 books, 161 prices, check 0 problems; `catalogue.xlsx` identical cell by cell and link by link to the M5 file except the `meta` timestamp |

## Changes

| Problem found | Change |
|---|---|
| A kill during a file write could leave a half-written file: a truncated Open Library / Google Books cache entry would crash every later offline run (`json.loads`), and a killed `wtb export` would leave a broken `catalogue.xlsx` | `fsutil.atomic_path`: temp file + `os.replace` for the HTTP cache, `catalogue.xlsx`, `proof.xlsx`, `review.xlsx`, `index.html`/`README.md`, the identify and offers CSV/JSON reports, normalised photos and screenshots |
| No way to test resume without touching the real cache | `$WTB_WORK_DIR` overrides `[paths] work_dir` |
| `wtb run` printed its Lens lines but did not log them | they go to `output/logs/lens.log`, like `wtb lens` |
| CLAUDE.md listed commands that do not exist (`wtb candidates`, `capture`, `eval identify`, a global `--offline`) and architecture.md said `--redo` invalidates later stages | both corrected; architecture.md says which stages cache per item and which recompute as a whole set |

Already resumable before M6 and now covered by the docs: Lens and offers cache per item and retry only
non-final results; upload adopts a file that reached Drive before a kill (M5: the 600 s limit killed the
first copy at 150 files and the rerun adopted them, no duplicates).

## Not tested live

Killing a live stage (Lens, offers, upload) was simulated offline, not done against the real sites:
those stages write into `output/` and the real Drive folder, which `WTB_WORK_DIR` does not redirect, and
a live rerun only repeats requests the cache already holds. The mechanism they share with ingest
(one SQLite commit per item, written right after the item) is what the real kill test exercises.

## Open issues carried forward
- rclone's shared Google client ID is being retired during 2026 (fallbacks in stages/upload-export.md).
- Owner items in [status.md](../status.md) (M2 bar approval, editions for photos #48/#60, listings with no edition stated).
