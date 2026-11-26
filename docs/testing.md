# Testing

## Principles
- **No live sites in the default test run.** `uv run pytest` is offline and deterministic. Live tests carry `@pytest.mark.live` and run only with `-m live`.
- **Recorded fixtures.** Every live request (Lens HTML, Open Library or Google Books JSON, shop HTML) is saved under `work/raw/`. Fixtures worth keeping are copied into `tests/fixtures/`, trimmed of anything personal.
- **Offline replay.** `--offline` re-runs parsing and scoring stages from the `work/` cache without a browser.

## What is tested offline
| Area | How |
|---|---|
| Parsers (Lens, 5 sites, Open Library, Google Books) | recorded HTML/JSON → expected structured output |
| Scoring and grouping | recorded Lens and candidate data + synthetic edge cases (same work in two languages, lookalike titles, stray spine) |
| Edition compatibility and offer filtering | table-driven cases (Kindle, set vs single volume, publisher aliases, year ±1) |
| Price parsing | `$1,234.56`, `£8.97`, `US$ 12.00`, `EUR 9,50`, bare numbers → UAH |
| Export | golden workbook: values, number formats, hyperlinks, sheet names, widths |
| Store and resume | kill-and-rerun simulation: completed items are not recomputed |

## Identification accuracy: ground-truth set
- **File:** `tests/groundtruth.yaml`.
- **Command:** `uv run wtb eval identify` runs the pipeline's own method against the set and reports per-field accuracy and confidence calibration.
- **Status: PROPOSED — awaiting owner confirmation.** The labels were read from the photos by the assistant during planning, plus general knowledge for years and publishers. They become ground truth only after the owner confirms or corrects them. Items marked `?` are unknown and will be scored as "not checked".

| Photo(s) | Author · title · language · publisher · year | Why chosen |
|---|---|---|
| 01 `20261022_104632` | Fredric Jameson · The Ideologies of Theory: Essays 1971–1986, Vol. 2: The Syntax of History · en · University of Minnesota Press · 1988 | title page; one volume of a 2-volume work |
| 06 `20261022_111016` | Ryan Patrick Hanley · Our Great Purpose: Adam Smith on Living a Better Life · en · Princeton University Press · 2019 | wrong EXIF rotation |
| 22 `20261022_114309` | Cécile Wajsbrot · Mann und Frau den Mond betrachtend · de · Liebeskind · 2003? | German translation of a French novel; glare |
| 27+28 `20261022_114406`, `_114422` | E. T. A. Hoffmann · Werke (4 vols) · de · Insel Verlag · ? | set: spines + title page of vol. 1 |
| 39+40 `20261022_114750`, `_114805` | Heinrich Heine · Sämtliche Werke in zwölf Bänden, ed. Gustav Karpeles (12 Bde. in 4 vols) · de · Max Hesse, Leipzig · ? — **plus** a separate book: Eduard Mörike · Werke (vol. 4–6) · de · ? · ? | set, stray volume, neighbouring book at the edge |
| 31 `20261022_114510` | David Brion Davis · The Problem of Slavery in the Age of Revolution, 1770–1823 (with a new preface) · en · Oxford University Press · 1999 | lookalike of #30 (…Age of Emancipation) |
| 48 `20261022_120704` | Tadeusz Konwicki · A Minor Apocalypse (tr. Richard Lourie) · en · Farrar, Straus and Giroux · 1983 | same work as #56, different language |
| 56 `20261022_120959` | Tadeusz Konwicki · Mała apokalipsa · pl · ? · ? | must not merge with #48 |
| 42 `20261022_120453` | Ștefan Ștefănescu (coord.) · Enciclopedia istoriografiei românești · ro · Editura Științifică și Enciclopedică · 1978 | Romanian title page |
| 50 `20261022_120736` | A. J. P. Taylor · The Struggle for Mastery in Europe 1848–1918 · en · Clarendon Press, Oxford · 1954 (may be a reprint) | year trap: reprints keep the original title-page year |

**Grouping expectations:** #27+#28 form one book, #39+#40 form one book, Mörike is split off, and #48 and #56 stay separate.

The pass bars are in [roadmap.md](roadmap.md).
