# M1 identification spike: run 1 report (2026-11-26)

**Method:** the pipeline's own method, free only: Google Lens in a visible Chromium, then Open Library and Google Books lookups, then deterministic scoring. No LLM and no paid API.
**Ground truth:** the 10 labels proposed in `tests/groundtruth.yaml`, **not yet confirmed by the owner**.

## Result: FAILS the proposed bar

| Measure | Bar | Run 1 |
|---|---|---|
| Correct author + title + language | ≥ 8/10 | **4/10** (first reported as 5/10; see note) |
| Correct publisher / edition | ≥ 6/10 | **4/9** scored |
| Year correct (informational) | — | 4/6 scored |
| High-confidence wrong answers | 0 | **2**: gt09 (author set to the publisher) and gt01 (Routledge instead of University of Minnesota Press), both `auto` |
| Sets merged (#27+#28, #39+#40) | 2/2 | **0/2** |
| #48 / #56 kept apart | yes | yes |
| Mörike split off | yes | no; the host photo went to review, but Mörike itself was never detected |
| Captchas | — | 0 in 12 Lens queries (plus 4 probe queries) |
| Lens time per photo | — | 67 s mean, including the 25–45 s pacing |
| Books sent to review | ≤ 15/75 | 5 of 12 books |

**Note (corrected 2026-11-26):** the first evaluator counted gt10 as correct although its title came out as "The" (`token_set_ratio` gives a one-word fragment a score of 100), and it did not count a confident wrong edition as a high-confidence error. Both rules are fixed in `evaluate.py`. Re-scoring every saved run with them changes only Run 1.

## Diagnosis

The Lens evidence contained the right work for all 10 items (rules-v2 later got 10/10 by re-parsing the same Lens output). Most failures come from my parser for the AI Overview text and match titles, not from Lens:

| Item | What Lens gave | What went wrong |
|---|---|---|
| gt01 Jameson | AI Overview correct | Author kept the descriptor "Marxist literary critic … Jameson" (still scored correct). **Real edition issue:** the ISBN in a Lens result URL is the Routledge edition, but the photographed title page says University of Minnesota Press. |
| gt03 Wajsbrot | No AI Overview; matches "Mann und Frau den Mond betrachtend: Roman : Wajsbrot, Cécile" | The consensus title picked a "Cecile wajsbrot – ZVAB" line. "Title : Author" splitting is missing. |
| gt04 Hoffmann | "appears to show a four-volume set of works by … E.T.A. Hoffmann published by Insel" | Lead phrase "appears to show" not recognised, so the title fell back to a Wikisource line. Grouping failed as a result. |
| gt05 Heine | #39 had no AI Overview; the top match was "Heinrich Heines sämtliche Werke. 12 Bände in 4 Bänden"; #40 was correct | The consensus picked the wrong cluster. **Mörike is not visible in any Lens output**, so a stray volume in a spine photo can't be detected without OCR or an LLM. |
| gt07 Minor Apocalypse | "a paperback copy of Tadeusz Konwicki's political satire novel A Minor Apocalypse (published by Aventura/Vintage…" | Possessive "X's … novel *Title*" form not parsed; publisher text not trimmed. |
| gt09 Enciclopedia | Correct publisher, year and coordinator | Author picked up the publisher; it went to `auto` because confidence was high. A confident-wrong case. |
| gt10 Taylor | "Publisher & Year: Clarendon Press, Oxford, 1954" | Combined key not parsed; a comma inside the parenthesis cut the author; title came out as "The" (first scored correct by mistake). |

## Interpretation
- **The hypothesis holds.** Lens identifies these books well: 0 captchas, and the right work was present for 10/10, including German, Polish and Romanian ones.
- **The bar failed because of fixable text-parsing bugs** (generic patterns, not label-specific tuning).
- **Two real limits of the free method:**
  1. ISBNs in Lens result URLs may belong to a *different* edition (gt01). They can't be trusted for the edition unless the publisher agrees with the photo.
  2. Stray or mixed volumes in spine photos (Mörike) are invisible to Lens. Every spine photo with more than one volume should go to review.

## Files
- `output/spikes/m1/run1/results.csv`: per-item expected vs got, status, confidence, reasons
- `output/spikes/m1/run1/summary.json`, `books.json`
- `output/spikes/m1/lens_screenshots/*.png`: Lens result page per photo
- `output/spikes/m1/lens_run.log`; raw Lens HTML and text in `work/raw/lens/`

---

# Run 2–5: method comparison (2026-11-26, same 10 confirmed items)

The owner asked to try different extraction methods, including a text query typed into Google's "Add to your search" box with the image ("бібліографія книги і де можна купити") and a cheap LLM (Haiku). All rows use the same scoring, grouping and Open Library lookups. Google Books was unavailable: the keyless daily quota was exhausted (HTTP 429), and it needs a free API key from a Google Cloud project.

| Method | Google requests per photo | AI Overview present | Author+title+lang | Publisher | Year | High-conf. wrong | Sets merged | Mörike | To review | Cost |
|---|---|---|---|---|---|---|---|---|---|---|
| Run 1: v1 parser, plain Lens | 2 | 9/12 | 4/10 | 4/9 | 4/6 | 2 | 0/2 | not seen | 5 | free |
| rules-v2, plain Lens | 2 | 9/12 | **10/10** | 7/9 | 5/6 | **0** | **2/2** | host → review | 4 | free |
| rules-v2, Lens + Ukrainian query | 2 | 12/12 | **10/10** | **8/9** | 5/6 | **0** | **2/2** | host → review | 3 | free |
| rules-v2, Lens + English query | 2 | 12/12 | **10/10** | **8/9** | 5/6 | **0** | **2/2** | host → review | 3 | free |
| Google AI Mode, structured question | 3 | — | detected all 5 spines incl. **Mörike** in the probe, then **"no response available" 3/3** | | | | | | | free, **unreliable** |
| Claude Haiku over the Lens text | 2 + 1 API call | — | **not run: no API key** | | | | | | | ≈ $0.0003/photo |

0 captchas in about 75 Google requests across all runs.

## Findings
- **Your text query helps.** With it, Google returned an AI Overview for 12/12 photos (9/12 without), including full bibliographic blocks: publisher, year, series, pages and **ISBNs** (e.g. Wajsbrot → Liebeskind 2003, Hoffmann → Insel 1967, Heine → Max Hesse c. 1898). The parser reads them, and ISBNs are checked against Open Library before use.
- **Ukrainian query caveat:** Google translates titles and places into Ukrainian ("Малий апокаліпсис", "Лейпциг"). The parser restores the original-script title, author and publisher. The English query gives the same accuracy without this risk.
- **AI Mode** is the only free method that saw the stray Mörike volume, but it stopped answering after one success. That looks like throttling, so it can't be a pipeline stage. Spine photos go to human review instead.
- **gt07 label probably wrong:** every method says *A Minor Apocalypse*, Aventura/Vintage paperback 1984. The photo shows the "A" (Aventura) logo, while the label says FSG 1983. Owner to check the copy.
- **Caveat (important):** rules-v2 was written while looking at these 10 items, so these numbers are optimistic. A held-out set of 11 new items is proposed in `tests/groundtruth_holdout.yaml` (labels need owner confirmation) to measure the method fairly.

## Files
`output/spikes/m1/run5-rules/`, `run5-rules-uk/`, `run5-rules-en/` (results.csv, summary.json, books.json) · `live_methods.log` · raw Lens text/HTML in `work/raw/lens/*_{uk,en}_all.*` · AI Mode raw text in `work/raw/aimode/`

---

# Held-out check (2026-11-26): 11 unseen items, parser frozen before the run

Method: Lens + English query + rules-v2 + Open Library. Labels confirmed by the owner before the run. The numbers below are the **first and only** held-out score; no code was changed between the Lens run and scoring.

| Measure | Bar (scaled) | Held-out |
|---|---|---|
| Author + title + language | ≥ 80% | **10/11 (91%)** |
| Publisher | ≥ 60% | **5/8 (63%)** as scored |
| Year | — | 4/5 |
| High-confidence wrong | 0 | **1 (fails)** |
| Cover + title page merged (ho11) | yes | yes |
| #60 / #64 kept apart | yes | yes |
| To review | ≤ 15/75 | 0/11 |
| Captchas | — | 0 (1 transient page-load failure, retried) |

## Misses
| Item | Got | Cause | Kind |
|---|---|---|---|
| ho03 Smith, Lectures on Rhetoric and Belles Lettres | language **fr** (everything else right) | Title-based language detection ("Belles Lettres") overrode the catalogue language | **pipeline bug**: detected language must not override a catalogue language; only an explicit Lens language may |
| ho02 Kilpatrick | "Andy Kilpatrick Publishing Empire" vs label "AKPE" | Same publisher, acronym | scoring artefact |
| ho11 Talbot Rice | "Thames & Hudson" vs "Thames and Hudson" | & vs and | scoring artefact |
| ho09 The Polish Complex | **Dalkey Archive 1998** (auto, year certain) vs label FSG 1982 | Google's overview picks an edition from the cover; the ISBN that "confirms" it came from a Google result too, so the two sources aren't independent | **edition risk**: the label may be wrong (as with #48), but the pipeline shouldn't be *certain* |

## Conclusion
- Identifying the **work** generalises: 10/11, plus 10/10 on the dev set.
- **Edition** is the weak point. Google's overview names *an* edition (often a reprint); without the copyright page we can't know which one the owner holds. A year/publisher backed only by Google-derived sources should be marked uncertain ("?") and flagged, not auto.

---

# Final (after owner-approved fixes, 2026-11-26)

Fixes:
1. A language guessed from the title no longer overrides a matching catalogue language.
2. Publisher matching handles & / and, acronyms (AKPE) and noise words (Verlag, Books, Inc).
3. **Edition certainty:** Google's overview and ISBNs found in Google results are treated as *one* source (Google's choice of edition from the cover). A year is certain only if the source says it is printed in the photo. Otherwise the year is exported as "1998?" and the book is `auto_flagged`: priced, with a "verify edition" note.

The evaluator now counts a confident (auto) wrong **edition** as a high-confidence error too. Labels gt07 and ho09 (edition unknown to the owner) are not scored for publisher/year.

| Set | Author+title+lang | Publisher | Year | High-conf. wrong | Groups | Status counts |
|---|---|---|---|---|---|---|
| Dev (10) | 10/10 | 8/8 | 5/5 | 0 | 2/2, apart ok | auto 1, flagged 6, review 3 |
| Held-out (11)* | 11/11 | 7/7 | 4/4 | 0 | 1/1, apart ok | auto 1, flagged 10, review 0 |

\*Seen once the fixes were made; the first held-out score was 10/11, 5/8, 1 high-confidence wrong.

**M1 verdict: pass** (owner decision 2026-11-26: fix, then move on to screenshots).

**Re-verified 2026-11-26** after two later fixes: the evaluator no longer accepts a title fragment ("The"), and an overview title keeps only the first of bracketed alternatives (gt04 "Werke [or Werke in vier Bänden]" → "Werke"). Offline re-score: dev 10/10, 8/8, 5/5, 0 high-confidence wrong; held-out (seen) 11/11, 7/7, 4/4, 0. Only the gt04 title changed.
