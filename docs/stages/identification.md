# Identification stages (0–4)

The goal is to turn photos into `Book` rows with a confidence score, routing anything uncertain to a human. The method is free by default: Google Lens in a browser, free bibliographic APIs and deterministic scoring. A Claude vision adapter exists as an option but stays off unless a key is provided and the owner approves the spend.

## 0 ingest
- Hash each file (sha256) and read EXIF (`DateTimeOriginal`, orientation).
- **EXIF orientation is not trusted.** In the first batch, photos #06, #07, #08 and #15 stay sideways after applying it. The normalised copy applies EXIF, then Lens handles any remaining rotation. If OCR comes back empty or garbled, `lens` retries with the image rotated 90°.
- Normalise to a 2000 px long edge (JPEG q90) to keep uploads small.
- A perceptual hash (`imagehash.phash`) flags near-duplicate shots with distance ≤ 6.

## 1 lens
- Open `https://www.google.com/imghp?hl=en`, click **Search by image** (`[aria-label="Search by image"]`), send the normalised photo to `input[type=file]`, and wait until "Visual matches" is rendered.
- Data is read from the **rendered DOM** (`innerText` and anchor texts), not from the raw HTML. Google's markup is obfuscated, and result anchors are `/goto?url=` redirects.
- Captured per photo:
  - **AI Overview** text from the "All" tab. In the M0 probes it named the book correctly, often with "Publisher:" and "Year:" lines. It is treated as one *claim* that the catalogue lookups must confirm, never as truth.
  - **Matches** on the "All" tab (`Source\nTitle`) and the "Exact matches" tab (`Title\n<dims>\n[date]\nSource`). An exact match means the same cover image, which is useful edition evidence.
  - **Real bookseller URLs** found in the raw HTML (Amazon `/dp/<ISBN-10>`, AbeBooks, ThriftBooks…) and the checksum-valid ISBNs in them.
  - Raw HTML, innerText, link lists and a screenshot, all under `work/raw/lens/` for offline replay.
- **Change from the plan:** Lens "Select text" OCR is not reachable in this flow (the button only focuses the search box). The AI Overview plus match titles replace OCR as the photo-side text.
- A results page with neither an AI Overview nor matches (e.g. Google's "Verifying your request" interstitial, seen in M3) is `failed`/`blocked`, never `ok`, and is retried on the next run.
- If a human clears a block after the typed query by going back (the only way past "Verifying your request", whose Continue just reloads it), the page is the image-only one. The stage checks that the query is on the page; if not, it types the query once more, and if that is refused too the photo is `blocked` with no results (retried on the next run). Image-only results are never saved as the query's (owner 2026-11-28; before this fix, 10 photos of `test-100` were cached that way and removed from the cache).
- Pacing: 25–45 s (random) between queries. On a captcha or "unusual traffic" page, pause for the human (see [architecture.md](../architecture.md#browser)).
- Google's terms forbid automated queries; the owner accepted this risk at personal, low volume ([decisions.md](../decisions.md)).

## 2 candidates
- Build a **Claim** (title, author, publisher, year, volumes, language):
  - from the AI Overview's lead sentence ("This is *X* by *Y*") and its `Key: value` lines; a `Title:` value loses `( … )` notes and bracketed alternatives ("Werke [or Werke in vier Bänden]" → "Werke"), while other brackets stay;
  - otherwise from the most-supported match title, cleaned of shop noise ("eBook", "Paperback", "… book by …", ISBNs).
- **Language:** detected on the claim title plus the agreeing cleaned match titles (short titles alone are ambiguous; author names are stripped because they bias detection). Undecided means empty, and resolve falls back to the catalogue language.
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

**Edition and year (revised after the M1 held-out check).** Google's AI Overview and ISBNs found in Google results reflect *one* choice of edition, made by Google from the cover. They are not independent confirmations. A year is `year_certain` only when the source says it is printed in the photo (e.g. a title page with a date). Otherwise the book is `auto_flagged` (priced, note "видання не підтверджено"; internal reports show the year with "?"). The note goes when the owner accepts all of the book's prices in the proof sheet (see offers-capture.md). A language guessed from the title never overrides a matching catalogue record's language. When the best record has no language, the languages of all matching records are voted; a book whose language is still unknown goes to review (a different language is a different book). An author like "Various …" or "Anonymous" marks an anthology: the editor named in the same line is used, or no author.

**Photos without an AI Overview (added in M3).** The claim title then comes from shop match titles and can be a fragment of another listing. If the best catalogue record's title contains that fragment, its author agrees and at least 2 Lens match titles support it, the catalogue title is used. If no publisher is stated anywhere, the edition whose ISBN appears in the most Lens result URLs is chosen (only a unique maximum of ≥ 2). That is still Google's choice, so the year stays uncertain ("verify edition"). Example: Carsten, *Revolution in Central Europe, 1918–1919*, University of California Press 1972, ISBN 9780520020849, confirmed by the owner.

**Edition and year (original plan).**
- Choose the candidate edition that matches language and publisher evidence.
- If the year isn't seen in the photo and more than one edition fits, set `year_certain = false` (exported as `1962?`) and add a note.
- If there is no edition evidence at all (only the work is known), route to review.

**Confidence bands** (thresholds tuned to keep review at ≤ 15 per 75 photos):
- `≥ 0.80`: `auto`
- `0.55–0.80` and no conflict: `auto_flagged` (priced, with a note)
- otherwise: `pending_review`

## 4 review
- `wtb review export` writes `work/review.xlsx` with one row per `pending_review` book: a thumbnail of the first photo, the photo names (the cell links to the first original photo, so a click opens it), the proposed row, the reasons, the Lens AI Overview excerpt (or match titles) and the top 3 catalogue candidates with scores.
- The editable (yellow) columns are `action` (accept / override / reject, a dropdown) and the override fields: `author`, `title`, `language`, `publisher`, `year`, `year_certain`, `volumes`, `quantity`, `isbn`, `note`. A blank override keeps the proposed value; `override` with no field filled is an error.
- A year typed in by the reviewer counts as certain (`year_certain = true`, read from the book in hand) unless `year_certain` is set to false.
- `add` creates a book the pipeline missed (e.g. a stray volume on a spine photo): leave `book_id` blank and fill in `photos` (file names), `author`, `title` and any other fields; it becomes an `accepted` book.
- `exception` keeps a book out of pricing for research by hand or more photos later (owner, 2026-11-26); on a row without `book_id` (with `photos`, `author`, `title`) it adds a missed book as an exception. Exceptions are listed in `output/identify/exceptions.csv`. Any other text in `action` is an error.
- `wtb review import` reads the decisions back into the cache (stage `review`, keyed by book id); every later `resolve` applies them, so books become `accepted` or `rejected`. Rows left blank stay pending. Nothing in `pending_review` reaches the offers stage.
- A photo whose Lens search failed or was blocked is never dropped: it becomes its own `pending_review` book with the Lens error as the reason.
- `wtb resolve <photos_dir>` writes `output/identify/books.csv`, `books.json` and `summary.json` (status counts, photos covered). `wtb run <photos_dir>` chains ingest → lens → resolve → review export.

## Optional: Claude adapter (off)
`llm/claude.py` would send the normalised photo plus the Lens titles to `claude-opus-5-5`, asking for structured output (author, title, language, publisher, year visible?, volumes). Cost is about $0.02 per photo, or about half that with the Batch API. It is enabled only by `identify.llm = true` in config, with `ANTHROPIC_API_KEY` set and the owner's approval.

## Batch flow (M7)
`wtb identify <batch>` runs these stages on `batches/<batch>/photos/` and writes a gate sheet `batches/<batch>/1-identify/review.xlsx` with every book (not only the uncertain ones); `wtb confirm identify <batch>` is gate 2.1. An `accept` on an `auto`/`auto_flagged` row confirms without caching a review decision, so the book keeps its status and edition note. See [../architecture.md](../architecture.md#batches-and-gates-m7).
