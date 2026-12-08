# Data model

All models are pydantic, in `src/whatthebook/models.py`. IDs are stable so that caching works across runs.

```text
Photo
  id            sha256(file bytes)[:12]
  path          original path
  taken_at      EXIF DateTimeOriginal (used for grouping)
  width, height
  phash         perceptual hash (near-duplicate detection)
  norm_path     normalised JPEG, upright where known, long edge 2000 px

LensResult                         (one per Photo)
  photo_id
  visual_matches[]  {title, url, source_domain}
  ocr_text      text Lens extracted from the photo
  raw_html_path, screenshot_path   audit and fixtures
  status        ok | blocked | failed

Candidate                          (many per Photo)
  source        openlibrary | googlebooks | lens
  work_key, edition_key            source ids
  title, subtitle, authors[], publisher, year, language, isbn[], cover_url
  query         the query that found it
  score         filled in by resolve

Book                               (one catalogue row)
  id            sha256(sorted photo_ids)[:12]
  photo_ids[]
  author, title, subtitle
  volumes       e.g. "12 Bde. in 4 vols"; null for single volumes
  language      ISO 639-1
  publisher, year
  year_certain  bool; exported as a plain year either way (an unconfirmed edition gets the note "видання не підтверджено")
  edition_evidence[]   e.g. ["publisher on cover", "title page year"]
  edition_key   chosen Candidate's edition key, if any
  confidence    0–1
  reasons[]     human-readable scoring trail
  status        auto | auto_flagged | pending_review | accepted | rejected | exception
  quantity      copies, default 1

ReviewDecision
  book_id, action (accept | override | reject | add | exception), overrides{field: value}, photos[] (for add), note, decided_at

SiteAttempt                        (one per Book × site; what M4 stores: the search, the kept offer, its screenshot)
  book_id, site, status ok | none | blocked | error, pinned_isbn
  offers_seen, offers_ok, rejected[]   examples of rejected offers with the reason
  price, currency, condition, url, offer_title, offer_publisher, offer_year
  screenshot, visible_price, checks{}, cover_inliers, failed_screenshots[], notes[], error

Offer                              (≤1 kept per Book × site; in code: sites/base.py, folded into SiteAttempt)
  book_id, site, url
  price         Decimal as shown on the page
  currency      ISO 4217
  condition     site's wording, normalised to used | new
  format        hardcover | paperback | other; Kindle/e-book/audio are rejected earlier
  title_seen, author_seen, publisher_seen, year_seen
  match_score   edition compatibility 0–1, plus reasons
  status        ok | none | blocked

Screenshot
  offer_id, slot (1–3), path        <Title_Slug>-<Site>-<slot>.jpg
  visible_price, visible_currency   read from the DOM at capture time
  checks        {price_matches, title_in_view, logo_in_view, no_overlay, no_captcha, edition_ok}
  ok            all checks passed
  sha256

DriveFile                          (one per uploaded screenshot; cached per (sha256 of the bytes, "drive"))
  screenshot_sha256, file_id, name, remote_path, local_path, shared, uploaded_at, shared_at
  web_view_link   (property) https://drive.google.com/file/d/<file_id>/view
```

Batch                              (stage "batch", item = batch name; M7)
  name, folder (batches/<name>/photos; inbox/<name> before 2026-12-08), created_at
  photos{photo_id: {id: "P001", name}}   assigned at gate 2.1, by time taken then file name; never renumbered
  books{book_id: "B001"}                 catalogue order; new books appended

Gate                               (stage "gate", item "<batch>:identify|capture|report")
  gate, confirmed_at, counts{}, fingerprint   sha256 of what was confirmed; a different current value = stale

## Workbook layout (export)

Follows the reference workbook's column order and Ukrainian headers. Prices are stored as numbers, not text.

| Col | Header | Content |
|---|---|---|
| A | Примітка | fixed short Ukrainian notes (year uncertain, set completeness, "пропозицій: 1 з 3", etc.) |
| B | Автор, назва | `Author. Title: Subtitle` (+ ` (12 Bde. in 4 vols)` for sets) |
| C | рік | int (no "?": an unconfirmed edition is shown by the note "видання не підтверджено", owner 2026-11-27) |
| D | кількість | int, default 1 |
| E–G | ціна 1–3 | number with currency number format (`[$$-409]#,##0.00`, `[$£-809]#,##0.00`, `#,##0.00 [$₴-422]`…), hyperlink to the Drive file |
| H | ціна середня | header kept, cells **empty**: the average is left to people (owner, 2026-11-27) |
| I | валюта | currency of E–G: one code when they agree (`USD`), else every price's code in column order (`USD, USD, GBP`). A one-currency row is averaged with `=AVERAGE(E2:G2)`; a mixed row needs a conversion first |
| J | book_id | the book's id in `work/state.db` and `output/index.html` (grey; for tracing a row back) |
| K | фото | **`table.xlsx` of the report folder only** (M8): the book's photo IDs `P001, P002` (files in `photos/`). There the price links are relative (`screenshots/B###_<file>`), everything else equals the Drive-mode catalogue |

Sheets:

- `Каталог`: books with at least one price.
- `нема пропозицій`: books with no offers on any site (blocked sites don't count as "no offers").
- `перевірка`: books still pending review or rejected, or with no price yet while a site is still blocked.
- `винятки`: exceptions kept out of pricing (sets, journal issues, stray volumes) for research by hand or more photos later.
- `meta`: run date, pipeline version, counts, where the links point (Drive, or a warning when some are still local), what the notes mean, and how to fill `ціна середня` by hand.

Notes in A (fixed short Ukrainian): `видання не підтверджено`, `пропозицій: N з 3`, `рік у пропозиції не вказано`, `ціну <Site> відхилено: інше видання` (a price exception), `вживаних примірників не знайдено`, `не перевірено: <sites>`; on `винятки`: `випуск журналу…`, `багатотомне видання…`, `окремий том із комплекту…`.

In legacy data, a bare number with no currency means UAH.
