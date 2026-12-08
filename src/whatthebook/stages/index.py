"""output/index.html + output/README.md: one local page that ties everything together. Per book: the
owner's photo(s), the Lens result page, the identification, and for every site in priority order the
attempt status, price, condition, listing link, screenshot and the raw search/item HTML. Offline; it only
reads the stage cache (work/state.db). Rebuilt by `wtb index` and at the end of every offers run/report."""

from __future__ import annotations

import html
import os
from collections import Counter
from pathlib import Path

from ..fsutil import write_text
from ..models import Book, LensResult, Photo, SiteAttempt
from . import ingest as ingest_stage
from . import lens as lens_stage
from .offers import PRICED_STATUSES, STAGE_PREFIX, VERSION, book_outcome, cover_summary, edition_confirmed

BOOKS_STAGE, BOOKS_VERSION = "books", 1
SITE_NAMES = {"abebooks": "AbeBooks", "amazon": "Amazon", "ebay": "eBay", "worldofbooks": "World of Books",
              "thriftbooks": "ThriftBooks"}

CSS = """
:root{--bg:#fafaf8;--card:#fff;--fg:#1d1d1b;--muted:#6b6b66;--line:#e4e3de;--ok:#1a7f37;--none:#8a8a85;
--bad:#b42318;--warn:#9a6700;--chip:#f0efea;--link:#0b57d0}
@media (prefers-color-scheme:dark){:root{--bg:#171716;--card:#21211f;--fg:#ecebe6;--muted:#a3a29c;--line:#383834;
--ok:#4ac26b;--none:#8f8e88;--bad:#ff7b72;--warn:#d4a72c;--chip:#2c2c29;--link:#8ab4f8}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
header{padding:20px 16px 8px;max-width:1280px;margin:auto}h1{font-size:22px;margin:0 0 4px}
.muted{color:var(--muted)}a{color:var(--link)}main{max-width:1280px;margin:auto;padding:0 16px 40px}
.bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0}
.bar button{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:16px;padding:4px 12px;cursor:pointer}
.bar button.on{background:var(--fg);color:var(--bg)}.bar input{flex:1;min-width:200px;padding:6px 10px;border:1px solid var(--line);
border-radius:8px;background:var(--card);color:var(--fg)}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;margin:12px 0;padding:14px;display:grid;
grid-template-columns:150px 1fr;gap:14px}.photos img{width:150px;border-radius:6px;display:block;margin-bottom:6px}
.card h2{font-size:16px;margin:0}.meta{margin:2px 0 6px}.chip{display:inline-block;background:var(--chip);border-radius:10px;
padding:1px 8px;margin:0 4px 2px 0;font-size:12px}details{margin:4px 0}summary{cursor:pointer;color:var(--muted)}
table{border-collapse:collapse;width:100%;margin-top:8px}td,th{border-top:1px solid var(--line);padding:6px 6px;
vertical-align:top;text-align:left}th{font-weight:600;color:var(--muted);font-size:12px}
td.shot img{width:220px;border-radius:4px;border:1px solid var(--line)}.price{font-weight:600;white-space:nowrap}
.s-ok{color:var(--ok);font-weight:600}.s-none,.s-not_needed,.s-not_tried{color:var(--none)}
.s-exception,.s-error,.s-blocked{color:var(--bad);font-weight:600}.s-unused{color:var(--warn)}
.small{font-size:12px}.files a{margin-right:8px;white-space:nowrap}
@media (max-width:720px){.card{grid-template-columns:1fr}.photos{display:flex;gap:6px}.photos img{width:110px}
td.shot img{width:150px}table,tbody,tr,td{display:block}th{display:none}td{border:0;padding:2px 0}tr{border-top:1px solid var(--line);padding:6px 0}}
"""

JS = """
const cards=[...document.querySelectorAll('.card')];let f='all';
function apply(){const q=document.getElementById('q').value.toLowerCase();
cards.forEach(c=>{c.style.display=(f==='all'||c.dataset.outcome===f)&&c.dataset.text.includes(q)?'':'none'})}
document.querySelectorAll('.bar button').forEach(b=>b.onclick=()=>{f=b.dataset.f;
document.querySelectorAll('.bar button').forEach(x=>x.classList.toggle('on',x===b));apply()});
document.getElementById('q').oninput=apply;
"""


def _e(s) -> str:
    return html.escape(str(s or ""))


def book_attempts(store, book: Book, sites: list[str], want: int) -> list[tuple[str, SiteAttempt | None, str]]:
    """(site, attempt, role) in priority order. role: used | not_needed | not_tried | unused (a cached ok
    attempt of a site after the `want`-th ok one) | the attempt's own status."""
    out, n_ok = [], 0
    for s in sites:
        a = store.get_any(book.id, STAGE_PREFIX + s, VERSION, SiteAttempt)
        if n_ok >= want:
            out.append((s, a, "unused" if a is not None and a.status == "ok" else "not_needed"))
            continue
        if a is None:
            out.append((s, None, "not_tried"))
            continue
        out.append((s, a, "used" if a.status == "ok" else a.status))
        n_ok += a.status == "ok"
    return out


def _rel(path: str | Path, root: Path, base: Path) -> str:
    if not path:
        return ""
    p = Path(path)
    p = p if p.is_absolute() else root / p
    return os.path.relpath(p, base) if p.exists() else ""


def write_index(cfg, store, sites: list[str], want: int = 3, books: list[Book] | None = None,
                out: Path | None = None, readme: bool = True) -> Path:
    """`out`/index.html for `books` (default: the current list `_all` into output/, plus output/README.md).
    A batch passes its own books and folder (batches/<batch>/index.html) and readme=False."""
    root, out = cfg.root, out or cfg.output_dir
    raw_dir = cfg.work_dir / "raw" / "offers"
    if books is None:
        books = [Book.model_validate(d) for d in store.get_json("_all", BOOKS_STAGE, BOOKS_VERSION) or []]
    lens_key = lens_stage.stage_name("en")  # the default multisearch query (config identify.lens_query)
    counts: Counter = Counter()
    cards = []
    for n, b in enumerate(books, 1):
        priced = b.status in PRICED_STATUSES
        rows = book_attempts(store, b, sites, want) if priced else []
        atts = [a for _, a, _ in rows if a is not None]
        oc = book_outcome(b, atts, sites, want, edition_confirmed(store, atts, want)) if priced else None
        outcome = oc["outcome"] if oc else f"not_priced_{b.status}"
        counts[outcome] += 1
        photos = []
        for pid, pname in zip(b.photo_ids, b.photo_names or b.photo_ids):
            ph = store.get(pid.split("#")[0], ingest_stage.STAGE, ingest_stage.VERSION, Photo)
            lr = store.get(pid.split("#")[0], lens_key, lens_stage.VERSION, LensResult)
            if not ph:
                continue
            thumb, orig = _rel(ph.norm_path, root, out), _rel(ph.path, root, out)
            lens = (f'<a class="small" href="{_e(_rel(lr.screenshot_path, root, out))}">Lens page</a>'
                    if lr and lr.screenshot_path else "")
            photos.append(f'<a href="{_e(orig or thumb)}"><img loading="lazy" src="{_e(thumb)}" alt=""></a>'
                          f'<div class="small muted">{_e(pname)} {lens}</div>')
        trs = []
        for s, a, role in rows:
            files = []
            if a is not None and role != "not_needed":  # a leftover none/error row of a site not needed is noise
                shot = a.screenshot if a.status == "ok" else (a.failed_screenshots[-1] if a.failed_screenshots else "")
                bdir = raw_dir / b.id
                for kind in ("search", "item", "error", "blocked"):
                    if (bdir / f"{s}_{kind}.html").exists():
                        files.append(f'<a href="{_e(_rel(bdir / f"{s}_{kind}.html", root, out))}">{kind}.html</a>')
                for fs in a.failed_screenshots:
                    if fs != shot and (r := _rel(fs, root, out)):
                        files.append(f'<a href="{_e(r)}">rejected capture</a>')
                img = _rel(shot, root, out)
                shot_html = (f'<a href="{_e(img)}"><img loading="lazy" src="{_e(img)}" alt=""></a>'
                             f'<div class="small muted">{_e(Path(shot).name)}</div>') if img else ""
                price = f"{a.price} {a.currency}" if a.price else ""
                listing = f'<a href="{_e(a.url)}">listing</a>' if a.url else ""
                why = "; ".join(a.notes + ([a.error[:160]] if a.error else []))
                rej = "<br>".join(_e(r) for r in a.rejected[:4])
                detail = (f'<div class="small">{_e(a.condition)} · seen {a.offers_seen}, matching {a.offers_ok}'
                          f'{" · cover inliers " + str(a.cover_inliers) if a.cover_inliers is not None else ""}</div>'
                          f'<div class="small muted">{_e(why)}</div>'
                          + (f'<details class="small"><summary>rejected offers</summary>{rej}</details>' if rej else ""))
            else:
                shot_html, price, listing, detail = "", "", "", ""
            label = {"used": "ok · priced", "unused": "ok · not needed", "not_needed": "not needed",
                     "not_tried": "not tried"}.get(role, role)
            cls = "ok" if role == "used" else role
            trs.append(f'<tr><td><b>{SITE_NAMES.get(s, s)}</b><div class="s-{cls} small">{_e(label)}</div></td>'
                       f'<td class="price">{_e(price)}<div class="small">{listing}</div></td><td>{detail}'
                       f'<div class="small files">{" ".join(files)}</div></td><td class="shot">{shot_html}</td></tr>')
        table = ("<table><tr><th>Site</th><th>Price</th><th>Offer, checks, raw pages</th><th>Screenshot</th></tr>"
                 + "".join(trs) + "</table>") if trs else \
            f'<p class="muted">Not priced: identification status <b>{_e(b.status)}</b>.</p>'
        year = (f'<span title="year from Google (Lens overview or the catalogue record of an ISBN in the Lens '
                f'results), not printed in the photo">{b.year}?</span>' if b.year and not b.year_certain
                else str(b.year or ""))
        meta = " · ".join(x for x in [_e(b.author), _e(b.publisher), year, _e(b.language), _e(b.volumes)] if x)
        chips = [f'<span class="chip">{_e(outcome.replace("_", " "))}</span>', f'<span class="chip">{_e(b.status)}</span>',
                 f'<span class="chip">ISBN {_e(b.isbn)}</span>' if b.isbn else '<span class="chip">no ISBN: title search</span>',
                 f'<span class="chip">confidence {b.confidence:.2f}</span>',
                 '<span class="chip">edition confirmed by owner (proof sheet)</span>' if oc and oc["confirmed"] else "",
                 f'<span class="chip">cover: {_e(cover_summary(oc["ok"]))}</span>' if oc and oc["ok"] else ""]
        notes = f'<div class="small">{_e("; ".join(oc["notes"]))}</div>' if oc and oc["notes"] else ""
        ident = ("<details><summary>identification evidence</summary><ul class='small'>"
                 + "".join(f"<li>{_e(x)}</li>" for x in b.edition_evidence + b.reasons) + "</ul></details>")
        text = f"{b.title} {b.author} {b.isbn} {b.id}".lower()
        cards.append(f'<section class="card" id="{b.id}" data-outcome="{_e(outcome)}" data-text="{_e(text)}">'
                     f'<div class="photos">{"".join(photos)}</div><div><h2>{n}. {_e(b.title)}</h2>'
                     f'<div class="meta muted">{meta}</div><div>{"".join(chips)}</div>{notes}{ident}{table}'
                     f'<div class="small muted">book id {b.id}</div></div></section>')
    buttons = ['<button class="on" data-f="all">all ' + str(len(books)) + "</button>"] + \
        [f'<button data-f="{_e(k)}">{_e(k.replace("_", " "))} {v}</button>' for k, v in sorted(counts.items())]
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>WhatTheBook catalogue</title><style>{CSS}</style></head>'
            f'<body><header><h1>WhatTheBook catalogue</h1><div class="muted">{len(books)} books from the photos. '
            f'Each card: photo → identification → sites in priority order → price, screenshot and the raw pages it '
            f'came from. Built offline from work/state.db; see README.md for the folder map.</div></header><main>'
            f'<div class="bar">{"".join(buttons)}<input id="q" placeholder="filter by title, author, ISBN, id"></div>'
            f'{"".join(cards)}</main><script>{JS}</script></body></html>')
    out.mkdir(parents=True, exist_ok=True)
    write_text(out / "index.html", page)
    if readme:
        write_text(out / "README.md", output_readme(counts, len(books)))
    return out / "index.html"


def output_readme(counts: Counter, n_books: int) -> str:
    oc = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    return f"""# output/ — what is where

Generated by `wtb index` (also at the end of `wtb offers` / `wtb offers-report`). Everything here is
git-ignored and can be rebuilt from `work/state.db`; only `docs/` is the written record.

**Batches are not here.** Every file of a batch (photos, gate sheets, screenshots, logs, report) is in its
own folder `batches/<batch>/` (see its README.md). `output/` holds the single-stage commands of the
pre-batch flow for books in no batch, and the spikes.

**Start with `index.html`**: one card per book ({n_books} books: {oc}). A card shows the owner's
photo, the Google Lens page, the identification, and for each site the status, price, listing link,
screenshot and the raw HTML it was read from.

```
output/
  index.html, README.md   the map (this file)
  catalogue.xlsx          the deliverable (`wtb export`): Каталог, нема пропозицій, перевірка, винятки, meta;
                          every price opens its screenshot on Google Drive (`wtb upload`)
  identify/               stages 0-4 (photos -> books)
    books.csv, books.json   one row per book: status, author, title, publisher, year, ISBN, photos
    exceptions.csv          books kept out of pricing (owner)
    summary.json
    eval/                   accuracy against tests/groundtruth*.yaml
    qa/                     spot-check contact sheets
  offers/                 stages 5-6 (books -> prices + screenshots)
    books.csv               one row per book: price1..3 (site), screenshot names, cover check, notes
    attempts.csv            one row per (book, site): status, price, visible price, url, screenshot, checks
    exceptions.csv          prices rejected by the visual audit
    proof.xlsx, proof/      `wtb proof build`: every price -> its screenshot, OCR-checked, with owner verdicts
    summary.json
    screens/                exactly the priced screenshots: <Title>-<Site>-<price column>.jpg
    rejected/               captures that failed a check, error pages, audit exceptions (never priced)
    unused/                 valid captures from a 4th/5th site that was not needed (never priced)
    qa/                     contact sheets (`wtb qa sample`)
  logs/                   identify.log, lens.log, offers.log: every live run, appended, with a header
  spikes/                 M1-M2 spike outputs (reports in docs/spikes/)
```

**How the pieces connect** (all keyed by ids):
- photo file `.local/assets/books_photos/<name>.jpg` → photo id (sha256[:12]) → `work/norm/<photo_id>.jpg`,
  Lens page `work/raw/lens/<photo_id>_en_all.{{png,html,txt}}`
- book id → `identify/books.csv` row (lists its photo names) → `offers/attempts.csv` rows (`book_id`)
- attempt → `screenshot` column (in `screens/`, `rejected/` or `unused/`) and the raw pages
  `work/raw/offers/<book_id>/<site>_search.html`, `<site>_item.html` (`_error.html` when it failed)
- the price cell equals `visible_price`, which is the outlined price in the screenshot
"""
