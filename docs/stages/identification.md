# Identification stages (0–4)

The goal is to turn photos into `Book` rows with a confidence score, routing anything uncertain to a human. The method is free by default: Google Lens in a browser, free bibliographic APIs and deterministic scoring. A Claude vision adapter exists as an option but stays off unless a key is provided and the owner approves the spend.

## 0 ingest
- Hash each file (sha256) and read EXIF (`DateTimeOriginal`, orientation).
- **EXIF orientation is not trusted.** In the first batch, photos #06, #07, #08 and #15 stay sideways after applying it. The normalised copy applies EXIF, then Lens handles any remaining rotation. If OCR comes back empty or garbled, `lens` retries with the image rotated 90°.
- Normalise to a 2000 px long edge (JPEG q90) to keep uploads small.
- A perceptual hash (`imagehash.phash`) flags near-duplicate shots with distance ≤ 6.

## 1 lens
- Open `https://lens.google.com/`, upload the normalised photo through the file input and wait for results.
- Save:
  - the visual-match result titles, URLs and source domains;
  - the Lens "Text" OCR output;
  - the raw HTML;
  - a screenshot for audit.
- Pacing: 25–45 s (random) between queries. On a captcha or "unusual traffic" page, pause for the human (see [architecture.md](../architecture.md#browser)).
- Google's terms forbid automated queries; the owner accepted this risk at personal, low volume ([decisions.md](../decisions.md)).

## 2 candidates
- Build queries from:
  - OCR lines: the largest or first lines, with author-like tokens detected by capitalised name patterns;
  - frequent n-grams across visual-match titles, stripped of shop noise ("Amazon.com", "Used", "Paperback", ISBNs).
- Query Open Library `search.json` (with User-Agent and the contact email from config), then Google Books `volumes?q=`. Collect the top N editions.
- Cache every response; the cached responses are the offline fixtures.

## 3 resolve
**Scoring.** For each photo, score each candidate as a weighted sum. The weights live in `config.toml` and are tuned in M1.

| Signal | How |
|---|---|
| OCR ↔ title/author | rapidfuzz `token_set_ratio` on normalised text |
| Lens titles ↔ candidate | share of visual matches whose title fuzzy-matches |
| Language | language detected on OCR text vs candidate language; a mismatch is a hard penalty |
| Publisher | publisher or imprint string found in OCR or Lens text (e.g. "Insel", "Routledge", "Clarendon") |
| Year | a 4-digit year or edition marker ("Elfte Auflage", "Second Edition") in OCR consistent with the candidate |
| Agreement | number of independent sources (OL, GB, Lens) naming the same work |

**Grouping photos into books.**
- **Merge** only when photos share the same chosen edition key, or when OCR token overlap ≥ threshold *and* the photos were taken within 3 minutes of each other.
- **Never merge** when:
  - languages differ (e.g. *A Minor Apocalypse* vs *Mała apokalipsa*), or
  - titles are similar but not identical (*Problem of Slavery in the Age of Revolution* vs *…of Emancipation*).
- **Spines:** OCR lines from spines are split per volume label ("1-3", "Bd. 2", "Volume Three"). Volumes with the same author and series form a set. A spine with a different author (the *Mörikes Werke* in the Heine photo) becomes its own book.
- **Neighbouring books:** text from a book partly visible at the edge of a frame is ignored unless it is the dominant text block.

**Edition and year.**
- Choose the candidate edition that matches language and publisher evidence.
- If the year isn't seen in the photo and more than one edition fits, set `year_certain = false` (exported as `1962?`) and add a note.
- If there is no edition evidence at all (only the work is known), route to review.

**Confidence bands** (thresholds tuned to keep review at ≤ 15 per 75 photos):
- `≥ 0.80`: `auto`
- `0.55–0.80` and no conflict: `auto_flagged` (priced, with a note)
- otherwise: `pending_review`

## 4 review
- `wtb review export` writes `work/review.xlsx` with one row per book needing review: thumbnails, OCR excerpt, the top 3 candidates with scores, and the reason it was flagged.
- The editable columns are `action` (accept / override / reject) and the override fields.
- `wtb review import` reads the decisions back. Nothing in `pending_review` reaches the offers stage.

## Optional: Claude adapter (off)
`llm/claude.py` would send the normalised photo plus the Lens titles to `claude-opus-5-5`, asking for structured output (author, title, language, publisher, year visible?, volumes). Cost is about $0.02 per photo, or about half that with the Batch API. It is enabled only by `identify.llm = true` in config, with `ANTHROPIC_API_KEY` set and the owner's approval.
