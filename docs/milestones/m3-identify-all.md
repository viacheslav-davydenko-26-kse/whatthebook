# M3: identify all 75 photos (2026-11-26)

**Method:** the M1 method unchanged in substance: Google Lens with the English "Add to your search" query → rules parser → Open Library / Google Books → deterministic scoring and grouping → review queue. Free; no paid API.

## Run
- `uv run wtb lens .local/assets/books_photos`: 75/75 photos (24 cached from M1, 51 new). About 60–90 s per photo with the 25–45 s Google pacing. **1 captcha** (photo 59), solved by the owner; **2 "Verifying your request" interstitials** that were first recorded as empty "ok" results (see fixes) and then re-run successfully.
- `uv run wtb resolve .local/assets/books_photos`: writes `output/identify/books.csv`, `books.json`, `summary.json`.
- `uv run wtb review export`: `work/review.xlsx`.

## Result
| Measure | Value | Bar |
|---|---|---|
| Photos covered (in a book or in review) | 75/75 | all |
| Books | 72 | — |
| `auto` / `auto_flagged` / `pending_review` | 2 / 65 / 5 | review ≤ 15 |
| Spot-check, 10 random auto-accepted books (seed 20261126, before the fixes) | 0 wrong work / author / language | 0 wrong |
| `/verify M3` spot-check on the final output (seed 1126003) | 0 wrong work / author / language; 1 edition doubtful but flagged "?" (Ambler, below) | 0 wrong |
| M1 dev / held-out re-run (offline) | 10/10, 11/11 work; 0 confident-wrong; groups ok | unchanged |

Grouping traps: #27+#28 merged (Hoffmann, review); #39+#40 merged (Heine, review: the reviewer adds the stray Mörike volume with action `add`); #48 ≠ #56; #60 ≠ #64; #30 ≠ #31; #61+#62 merged.

Review queue (5): Jameson vol. 2 (one volume of a set), *Bucknell Review* 1970 (a journal issue, no catalogue match), Hoffmann *Werke* (set), Heine *Sämtliche Werke* + Mörike (set + stray volume), Carsten (no AI overview; the match-title fallback picked a wrong title "Central Europe /": the real book is *Revolution in Central Europe 1918–1919*, University of California Press 1972).

## Fixes made during M3 (owner rules: fail loudly; a language is never guessed)
| Problem found | Fix |
|---|---|
| Google showed a "Verifying your request" interstitial; Lens recorded **0 matches, no overview, status ok**: two photos would have silently had no evidence | the phrase is now a block marker (the run waits for it to clear); an empty results page is `failed`/`blocked`, never `ok`; cached empty results are retried |
| *A Coffin for Dimitrios* had an empty language, then `fr` from statistical detection on match titles | language falls back to a vote over matching catalogue records with a language; a book whose language is still unknown goes to review |
| "Various Romanian authors" taken as the author; it stripped "Romanian" from the title (*Short Stories*); found by eye **outside** the spot-check sample | "Various / Anonymous / …" authors are anthologies: the editor ("selected and introduced by Olivia Manning") is used, or no author |
| A Lens failure dropped the photo from the output | a photo without a usable Lens result becomes its own `pending_review` book |
| The review sheet could not add a book the pipeline missed (Mörike) | action `add` (photos + author + title) creates an `accepted` manual book |

## New code
- `stages/review.py`: `export_review`, `import_review`, `apply_decisions`; `ReviewDecision` in `models.py`.
- CLI: `wtb resolve`, `wtb review export|import`, `wtb run` (ingest → lens → resolve → review export).
- Tests: `tests/test_review_offline.py`, plus claim and Lens tests (29 offline tests).

## Open issues carried forward
- **Flagged editions can be wrong.** *A Coffin for Dimitrios*: the row says Carroll & Graf 1996? (Google's ISBN 9780786703647), but the cover in the photo looks like the Vintage Crime / Black Lizard design. The row is `auto_flagged` ("verify edition"), so it is not a confident-wrong answer. In M4, offers for `auto_flagged` books must not be pinned to Google's ISBN without checking the cover; otherwise the price is for the wrong edition.
- Only the first author is kept (Buzan & Little → Buzan).
- Almost every row is `auto_flagged` (edition is Google's guess from the cover): offers must keep "verify edition" notes (M4).
- *Of Permanent Value*: title carries the 2004 edition name ("More in '04, California Edition"); edition unconfirmed.
- Match-title fallback without an AI overview can pick a wrong work (Carsten); it went to review this time because there was no edition evidence.
- The owner should fill in `work/review.xlsx` (5 rows) and run `wtb review import` before M4.

## Owner review (2026-11-26)
`wtb review import` of the owner's `work/review.xlsx` (the original is kept as `work/review.owner-original.xlsx`):
- accepted: Jameson vol. 2; Carsten (after the pipeline fix below; the owner confirmed ISBN 9780520020849);
- exceptions (not priced; research by hand or more photos later): *Bucknell Review* 1970, Hoffmann *Werke*, Heine *Sämtliche Werke*, plus the stray Mörike *Werke* volume added from the Heine photo.

The owner asked for "better research" on Carsten rather than a hand fix. The resolver now replaces a fragment title with the catalogue title, and picks the most frequent Lens ISBN when no publisher is stated (see docs/stages/identification.md). This changed only the Carsten row out of 72.

Final state: 73 books (incl. Mörike): 2 auto, 65 auto_flagged, 2 accepted, 4 exceptions, 0 pending review. 69 books go on to M4.
