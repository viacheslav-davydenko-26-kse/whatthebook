"""`wtb` command line. Stages are added milestone by milestone (see docs/status.md)."""

from __future__ import annotations

from pathlib import Path

import typer
import yaml

from . import config as config_mod
from .fsutil import atomic_path, write_text
from .store import Store

app = typer.Typer(no_args_is_help=True, add_completion=False)

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp"}

# Output layout of the single-stage commands for books in no batch (see output/README.md, written by
# `wtb index`). A batch's files live in batches/<batch>/ instead (layout.py).
IDENTIFY_OUT = Path("output/identify")  # stages 0-4: books.csv / books.json / exceptions.csv / summary.json
OFFERS_OUT = Path("output/offers")      # stages 5-6: attempts/books/exceptions csv, screens/, rejected/, unused/
LOGS_OUT = Path("output/logs")          # one log per live command, appended run after run


def _run_logger(name: str, logs_dir: Path = LOGS_OUT):
    """Echo to the terminal and append to <logs_dir>/<name>.log (a batch's logs/ or output/logs), with a
    header per run."""
    import sys
    from datetime import datetime
    logs_dir.mkdir(parents=True, exist_ok=True)
    f = (logs_dir / f"{name}.log").open("a", buffering=1)
    f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} wtb {' '.join(sys.argv[1:])}\n")

    def log(msg: str) -> None:
        typer.echo(msg)
        f.write(f"{datetime.now():%H:%M:%S} {msg}\n")
    return log


def _ctx():
    cfg = config_mod.load()
    return cfg, Store(cfg.work_dir / "state.db")


def _photo_paths(src: Path, names: list[str] | None = None) -> list[Path]:
    paths = sorted(p for p in src.iterdir() if p.suffix.lower() in PHOTO_EXT)
    if names:
        paths = [p for p in paths if p.name in set(names)]
    return paths


def _gt_names(gt_file: Path) -> list[str]:
    gt = yaml.safe_load(gt_file.read_text())
    return [p for item in gt["items"] for p in item["photos"]]


@app.command()
def ingest(src: Path, groundtruth: Path | None = typer.Option(None, help="limit to photos in this ground-truth file")):
    """Stage 0: hash and normalise photos."""
    from .stages.ingest import ingest as run, near_duplicates
    cfg, store = _ctx()
    photos = run(_photo_paths(src, _gt_names(groundtruth) if groundtruth else None), cfg, store)
    typer.echo(f"ingested {len(photos)} photos")
    for a, b, d in near_duplicates(photos):
        typer.echo(f"near-duplicate: {a} {b} (distance {d})")


@app.command()
def lens(src: Path, groundtruth: Path | None = typer.Option(None), redo: bool = False,
         variant: str = typer.Option("", help="cache key for a query variant, e.g. 'uk' or 'en'"),
         query: str = typer.Option("", help="text typed into 'Add to your search' (multisearch)")):
    """Stage 1: Google Lens in a visible browser (live; pauses on captcha)."""
    from .browser import open_browser
    from .stages.ingest import ingest as run_ingest
    from .stages.lens import run_lens
    cfg, store = _ctx()
    if not query and not variant:  # default: the configured multisearch query, cached as variant "en"
        query = cfg.section("identify").get("lens_query", "")
        variant = "en" if query else ""
    photos = run_ingest(_photo_paths(src, _gt_names(groundtruth) if groundtruth else None), cfg, store)
    log = _run_logger("lens")
    with open_browser(cfg) as br:
        for i, p in enumerate(photos, 1):
            r = run_lens(p, br, cfg, store, redo=redo, variant=variant, query_text=query)
            log(f"[{i}/{len(photos)}] {p.name}: {r.status} {r.seconds}s "
                       f"matches={len(r.matches)} isbns={len(r.isbns)} captchas={r.captchas} "
                       f"ai={'yes' if r.ai_overview else 'no'} {r.error}", )
            if br.give_up:
                log(br.stop_message())
                raise typer.Exit(1)


@app.command()
def aimode(src: Path, groundtruth: Path | None = typer.Option(None), redo: bool = False):
    """Lens upload + a structured question in Google AI Mode (free; live)."""
    from .browser import open_browser
    from .stages.ingest import ingest as run_ingest
    from .stages.lens import run_aimode
    cfg, store = _ctx()
    photos = run_ingest(_photo_paths(src, _gt_names(groundtruth) if groundtruth else None), cfg, store)
    with open_browser(cfg) as br:
        for i, p in enumerate(photos, 1):
            r = run_aimode(p, br, cfg, store, redo=redo)
            n = r.answer.count("TITLE:")
            typer.echo(f"[{i}/{len(photos)}] {p.name}: {r.status} {r.seconds}s books_listed={n} "
                       f"captchas={r.captchas} {r.error}")
            if r.status == "ok":
                br.missed = 0
            if br.give_up:
                typer.echo(br.stop_message())
                raise typer.Exit(1)


def _identify(src: Path, groundtruth: Path | None, offline: bool, method: str = "rules",
              lens_variant: str = "", keep_missing: bool = False, progress: bool = False):
    """Candidates + resolve over cached Lens results. With `keep_missing`, a photo without a usable
    Lens result becomes its own pending_review book instead of being skipped."""
    from .biblio.googlebooks import GoogleBooks
    from .biblio.http import CachedJSON
    from .biblio.openlibrary import OpenLibrary
    from .models import LensResult, Photo
    from .stages import candidates as cand_stage
    from .stages import ingest as ingest_stage
    from .stages import lens as lens_stage
    from .stages.resolve import evaluate_photo, resolve_groups
    cfg, store = _ctx()
    email = cfg.section("openlibrary").get("contact_email", "")
    ua = "WhatTheBook/0.1" + (f" ({email})" if email else "")
    cache = cfg.work_dir / "raw" / "biblio"
    ol = OpenLibrary(CachedJSON(cache, float(cfg.section("openlibrary").get("min_interval", 1.1)), ua, offline))
    gb = GoogleBooks(CachedJSON(cache, float(cfg.section("googlebooks").get("min_interval", 1.0)), ua, offline))
    names = _gt_names(groundtruth) if groundtruth else None
    evs, missing = [], []
    paths = list(_photo_paths(src, names))
    if progress:
        typer.echo(f"catalogue lookups (Open Library, Google Books) and scoring for {len(paths)} photos; "
                   "no browser needed")
    for i, path in enumerate(paths, 1):
        if progress:
            typer.echo(f"  [{i}/{len(paths)}] {path.name}")
        import hashlib
        pid = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        photo = store.get(pid, ingest_stage.STAGE, ingest_stage.VERSION, Photo)
        lens = store.get(pid, lens_stage.stage_name(lens_variant), lens_stage.VERSION, LensResult)
        if not (photo and lens):
            missing.append(path.name)
            if not (keep_missing and photo):
                continue
            row = store.db.execute("SELECT status, data FROM results WHERE item_id=? AND stage=?",
                                   (pid, lens_stage.stage_name(lens_variant))).fetchone()
            lens = LensResult.model_validate_json(row[1]) if row else \
                LensResult(photo_id=pid, status="failed", error="no Lens result")
            if lens.status == "ok":
                lens.status = "failed"
            evs.append(evaluate_photo(photo, lens, cand_stage.PhotoIdentification(
                photo_id=pid, claim=cand_stage.Claim())))
            continue
        lens = lens_stage.reparse_offline(lens, cfg, lens_variant)  # parser fixes apply offline
        if method == "aimode":
            from .models import AiModeResult
            am = store.get(pid, lens_stage.AIMODE_STAGE, lens_stage.AIMODE_VERSION, AiModeResult)
            lens.aimode_answer = am.answer if am else ""
        ident = cand_stage.identify_photo(lens, ol, gb, method)
        store.put(pid, f"{cand_stage.STAGE}-{method}{lens_variant}", cand_stage.VERSION, ident)
        evs.append(evaluate_photo(photo, lens, ident))
        for k, other in enumerate(ident.claim.others):  # other works in the same photo
            o_ident = cand_stage.PhotoIdentification(photo_id=pid, claim=other,
                                                     candidates=cand_stage.gather_candidates(other, lens, ol, gb))
            o_photo = photo.model_copy(update={"id": f"{pid}#{k + 1}"})
            evs.append(evaluate_photo(o_photo, lens, o_ident))
    pairs = resolve_groups(evs, cfg.section("identify"))
    return cfg, store, evs, pairs, missing


@app.command("spike-identify")
def spike_identify(src: Path, groundtruth: Path | None = typer.Option(None), offline: bool = False,
             method: str = typer.Option("rules", help="claim extractor: rules | aimode | haiku | v1"),
             lens_variant: str = typer.Option("en", help="Lens cache variant: 'en' (default query), 'uk', or ''")):
    """M1 spike: candidates + resolve from cached Lens results, any claim extractor (no review applied)."""
    cfg, store, evs, pairs, missing = _identify(src, groundtruth, offline, method, lens_variant)
    books = [b for b, _ in pairs]
    for b in books:
        store.put(b.id, "resolve", 1, b)
        typer.echo(f"{b.status:15} {b.confidence:.2f}  {b.author} · {b.title} · {b.language} · "
                   f"{b.publisher} · {b.year}{'' if b.year_certain else '?'}  [{', '.join(b.photo_names)}]")
    if missing:
        typer.echo(f"missing lens results: {missing}")


BOOKS_STAGE, BOOKS_VERSION = "books", 1  # the current list of resolved books, stored under item "_all"


def _resolve_all_photos(src: Path, offline: bool) -> tuple:
    """Candidates + resolve over every photo in `src`; review decisions applied; books cached."""
    from .stages.review import apply_decisions
    cfg, store, evs, pairs, missing = _identify(src, None, offline, "rules", "en", keep_missing=True,
                                                progress=not offline)
    books = apply_decisions([b for b, _ in pairs], store)
    groups = [g for _, g in pairs]
    pairs = [(b, groups[i] if i < len(groups) else []) for i, b in enumerate(books)]  # added books: no evidence
    store.put_json("_all", BOOKS_STAGE, BOOKS_VERSION, [b.model_dump(mode="json") for b in books])
    return cfg, store, pairs, missing


def _write_books_report(pairs, out: Path) -> dict:
    import csv
    import json
    from collections import Counter
    out.mkdir(parents=True, exist_ok=True)
    books = [b for b, _ in pairs]
    with atomic_path(out / "books.csv") as tmp, tmp.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["book_id", "status", "confidence", "author", "title", "volumes", "language",
                    "publisher", "year", "year_certain", "isbn", "photos", "reasons"])
        for b in books:
            w.writerow([b.id, b.status, b.confidence, b.author, b.title, b.volumes, b.language, b.publisher,
                        b.year or "", b.year_certain, b.isbn, " ".join(b.photo_names), " | ".join(b.reasons)])
    write_text(out / "books.json", json.dumps([b.model_dump(mode="json") for b in books], indent=1,
                                               ensure_ascii=False))
    with atomic_path(out / "exceptions.csv") as tmp, tmp.open("w", newline="") as f:  # kept out of pricing (owner, 2026-11-26)
        w = csv.writer(f)
        w.writerow(["book_id", "author", "title", "volumes", "language", "publisher", "year", "photos", "reasons"])
        for b in books:
            if b.status == "exception":
                w.writerow([b.id, b.author, b.title, b.volumes, b.language, b.publisher, b.year or "",
                            " ".join(b.photo_names), " | ".join(b.reasons)])
    photos = {n for b in books for n, i in zip(b.photo_names, b.photo_ids) if "#" not in i}
    summary = {"books": len(books), "photos_covered": len(photos),
               "status": dict(Counter(b.status for b in books)),
               "lens_failed": sorted({e.photo.name for _, g in pairs for e in g if e.lens.status != "ok"})}
    write_text(out / "summary.json", json.dumps(summary, indent=1, ensure_ascii=False))
    return summary


@app.command()
def resolve(src: Path, offline: bool = False, out: Path = IDENTIFY_OUT):
    """Stages 2-3 for every photo: candidates + resolve (+ cached review decisions); writes books.csv."""
    import json
    cfg, store, pairs, missing = _resolve_all_photos(src, offline)
    for b, _ in pairs:
        typer.echo(f"{b.status:15} {b.confidence:.2f}  {b.author} · {b.title} · {b.language} · "
                   f"{b.publisher} · {b.year or ''}{'' if b.year_certain else '?'}  [{', '.join(b.photo_names)}]")
    typer.echo(json.dumps(_write_books_report(pairs, out), indent=1, ensure_ascii=False))


review_app = typer.Typer(no_args_is_help=True, help="Human review queue (work/review.xlsx).")
app.add_typer(review_app, name="review")


@review_app.command("export")
def review_export(src: Path = Path(".local/assets/books_photos"), offline: bool = True,
                  path: Path | None = None):
    """Write every pending_review book to work/review.xlsx."""
    from .stages.review import export_review
    cfg, store, pairs, _ = _resolve_all_photos(src, offline)
    path = path or cfg.work_dir / "review.xlsx"
    items = [(b, g) for b, g in pairs if b.status == "pending_review"]
    n = export_review(items, path)
    typer.echo(f"{n} books to review -> {path}")


@review_app.command("import")
def review_import(path: Path | None = None, src: Path = Path(".local/assets/books_photos")):
    """Read decisions (accept / override / reject) from work/review.xlsx."""
    from .stages.review import import_review
    cfg, store = _ctx()
    path = path or cfg.work_dir / "review.xlsx"
    ds = import_review(path, store)
    typer.echo(f"imported {len(ds)} decisions: " + ", ".join(f"{d.book_id}={d.action}" for d in ds))
    _, _, pairs, _ = _resolve_all_photos(src, True)
    from collections import Counter
    typer.echo(f"statuses now: {dict(Counter(b.status for b, _ in pairs))}")
    _write_books_report(pairs, IDENTIFY_OUT)


def _lens_photos(cfg, store, photos, logs_dir: Path = LOGS_OUT) -> int:
    """Stage 1 for the photos with no usable cached Lens result (default query, variant "en"). Chromium
    is opened only if at least one photo needs a query. Returns the number of photos queried."""
    from .models import LensResult
    from .stages import lens as lens_stage
    query = cfg.section("identify").get("lens_query", "")
    variant = "en" if query else ""
    todo = []
    for p in photos:
        cached = store.get(p.id, lens_stage.stage_name(variant), lens_stage.VERSION, LensResult)
        if not cached or lens_stage.is_empty(cached):
            todo.append(p)
    log = _run_logger("lens", logs_dir)
    log(f"lens: {len(photos) - len(todo)} of {len(photos)} photos cached, {len(todo)} to query"
        + ("" if todo else " (browser not opened)"))
    if not todo:
        return 0
    from .browser import open_browser
    with open_browser(cfg) as br:
        for i, p in enumerate(todo, 1):
            r = lens_stage.run_lens(p, br, cfg, store, variant=variant, query_text=query)
            log(f"[{i}/{len(todo)}] lens {p.name}: {r.status} {r.seconds}s captchas={r.captchas} {r.error}")
            if br.give_up:  # stop before resolve and the gate sheet
                log(br.stop_message())
                raise typer.Exit(1)
    return len(todo)


@app.command()
def run(src: Path, offline: bool = False, out: Path = IDENTIFY_OUT):
    """Stages 0-4: ingest -> lens -> candidates -> resolve -> review export. Resumable: rerun after a kill.
    Then: review import, offers, proof, upload, export (docs/run-guide.md)."""
    import json
    from .stages.ingest import ingest as run_ingest
    from .stages.review import export_review
    cfg, store = _ctx()
    photos = run_ingest(_photo_paths(src), cfg, store)
    typer.echo(f"ingested {len(photos)} photos")
    if not offline:
        _lens_photos(cfg, store, photos)
    cfg, store, pairs, _ = _resolve_all_photos(src, offline)
    typer.echo(json.dumps(_write_books_report(pairs, out), indent=1, ensure_ascii=False))
    items = [(b, g) for b, g in pairs if b.status == "pending_review"]
    typer.echo(f"{export_review(items, cfg.work_dir / 'review.xlsx')} books to review -> work/review.xlsx")


def _priced_books(store) -> list:
    """Books that go on to offers (M4): auto / auto_flagged / accepted, in catalogue order."""
    from .models import Book
    from .stages.offers import PRICED_STATUSES
    data = store.get_json("_all", BOOKS_STAGE, BOOKS_VERSION)
    if data is None:
        raise typer.BadParameter("no resolved books cached: run `wtb resolve <photos_dir>` first")
    return [b for b in (Book.model_validate(d) for d in data) if b.status in PRICED_STATUSES]


def _offer_dirs(cfg, out: Path) -> dict:
    dirs = {"screens": out / "screens", "rejected": out / "rejected", "raw": cfg.work_dir / "raw" / "offers"}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def _sites(cfg, sites: str) -> list[str]:
    from .stages.offers import DEFAULT_SITES
    return sites.split(",") if sites else cfg.section("offers").get("sites", DEFAULT_SITES)


@app.command()
def offers(book: list[str] = typer.Option([], help="book id(s); default: every priced book"),
           sites: str = typer.Option("", help="comma-separated site modules; default: config [offers].sites"),
           redo: bool = typer.Option(False, help="ignore cached ok/none attempts"),
           limit: int = typer.Option(0, help="only the first N books (0 = all)"),
           sequential: bool = typer.Option(False, help="one browser, one site at a time (the M2-M4 mode)")):
    """Stages 5-6: cheapest used offer per site (3 sites per book) with a checked screenshot. Live,
    resumable: ok/none attempts are cached; blocked/error ones are retried on the next run.
    By default each site runs in its own browser in parallel (per-site pacing unchanged).
    A book of a batch is captured into that batch's folder (batches/<batch>/2-capture/), others into
    output/offers/. For a whole batch use `wtb capture BATCH`."""
    from .layout import batch_paths
    from .stages import batch as bt
    cfg, store = _ctx()
    # --book: a book of any batch (not only the current list); otherwise every priced book of the current list
    books = [b for b in _priced_known(store) if b.id in book] if book else _priced_books(store)
    if limit:
        books = books[:limit]
    owner = bt.batch_of(store)
    for name in dict.fromkeys(owner.get(b.id) for b in books):
        group = [b for b in books if owner.get(b.id) == name]
        _run_offers(cfg, store, group, _sites(cfg, sites), redo, sequential,
                    batch_paths(cfg, name) if name else None)


def _priced_known(store) -> list:
    from .stages.batch import known_books
    from .stages.offers import PRICED_STATUSES
    return [b for b in known_books(store) if b.status in PRICED_STATUSES]


def _run_offers(cfg, store, books, site_list: list[str], redo: bool, sequential: bool, bp=None) -> dict:
    """Stages 5-6 for `books`, then the offers reports. With `bp` (a batch's BatchPaths) screenshots, reports
    and the log go into the batch folder, else into output/. Screenshot names come from every known book
    (all batches), so two batches never share a file name."""
    from .browser import open_browser
    from .stages.offers import book_slugs, run_book
    slugs = book_slugs(_priced_known(store))
    for b in books:
        slugs.setdefault(b.id, book_slugs([b])[b.id])
    want = int(cfg.section("offers").get("prices_per_book", 3))
    dirs = _offer_dirs(cfg, bp.capture if bp else OFFERS_OUT)
    log = _run_logger("offers", bp.logs if bp else LOGS_OUT)
    if not sequential:
        from .stages.parallel import run_parallel
        run_parallel(books, store, site_list, slugs, dirs, cfg.browser_profile, redo=redo, want=want, log=log)
    else:
        with open_browser(cfg) as br:
            for i, b in enumerate(books, 1):
                log(f"[{i}/{len(books)}] {b.id} {b.author} · {b.title[:60]} · ISBN {b.isbn or '-'}")
                run_book(br, b, store, site_list, slugs[b.id], dirs, redo=redo, want=want, log=log)
                if br.give_up:
                    log(br.stop_message())
                    break
    s = _offers_report(cfg, store, site_list, want, bp)
    log(f"summary: {s['outcomes']} prices={s['prices_filled']} attempts={s['attempts']}")
    return s


@app.command("offers-exception")
def offers_exception(book_id: str, site: str, reason: str = typer.Option(..., help="why the price is rejected")):
    """Reject one captured price after the visual audit (e.g. wrong edition): it is never priced or retried,
    and it is listed in output/offers/exceptions.csv. The screenshot moves to rejected/ for the record."""
    from .layout import batch_paths
    from .stages.batch import batch_of
    cfg, store = _ctx()
    name = batch_of(store).get(book_id)
    _price_exception(store, book_id, site, reason, batch_paths(cfg, name).logs if name else LOGS_OUT)
    typer.echo(f"then: uv run wtb offers-report{f' --batch {name}' if name else ''}")


def _price_exception(store, book_id: str, site: str, reason: str, logs_dir: Path = LOGS_OUT) -> None:
    from .models import SiteAttempt
    from .stages.offers import STAGE_PREFIX, VERSION
    a = store.get_any(book_id, STAGE_PREFIX + site, VERSION, SiteAttempt)
    if a is None or a.status != "ok":
        raise typer.BadParameter(f"no ok attempt for {book_id} on {site}")
    shot = Path(a.screenshot)
    if shot.exists():
        dst = shot.parent.parent / "rejected" / shot.name  # screens/ -> rejected/ of the same capture folder
        dst.parent.mkdir(parents=True, exist_ok=True)
        shot.rename(dst)
        a.failed_screenshots.append(str(dst))
    a.status = "exception"
    a.notes.append(f"exception: {reason}")
    store.put(book_id, STAGE_PREFIX + site, VERSION, a, status=a.status)
    _run_logger("offers", logs_dir)(f"{book_id} {site}: {a.price} {a.currency} -> exception ({reason})")


@app.command("offers-report")
def offers_report(sites: str = typer.Option(""),
                  batch: str = typer.Option("", help="rebuild batches/BATCH/2-capture/ and its index.html")):
    """Rebuild the offers reports (*.csv, summary.json) and index.html from the cache (offline): of one
    batch with --batch, else output/offers/ and output/index.html for the current book list."""
    from .layout import batch_paths
    cfg, store = _ctx()
    site_list = _sites(cfg, sites)
    bp = batch_paths(cfg, batch) if batch else None
    s = _offers_report(cfg, store, site_list, int(cfg.section("offers").get("prices_per_book", 3)), bp)
    import json
    typer.echo(json.dumps(s, indent=1, ensure_ascii=False))


def _offers_report(cfg, store, site_list: list[str], want: int, bp=None) -> dict:
    """The offers reports and index.html: of the batch `bp` (its 2-capture/ and index.html), else of the current
    book list in output/."""
    import csv
    import json
    from collections import Counter
    from .models import SiteAttempt
    from .stages.batch import load_books
    from .stages.offers import (PRICED_STATUSES, STAGE_PREFIX, VERSION, book_outcome, cover_summary,
                                edition_confirmed, fix_slots)
    out = bp.capture if bp else OFFERS_OUT
    out.mkdir(parents=True, exist_ok=True)
    all_books = None
    if bp:
        all_books = load_books(store, bp.name)
        if all_books is None:
            raise typer.BadParameter(f"batch {bp.name!r} has no books yet: run `wtb identify {bp.name}` first")
        books = [b for b in all_books if b.status in PRICED_STATUSES]
    else:
        books = _priced_books(store)
    rows, outcomes = [], []
    for b in books:
        attempts = []
        for s in site_list:  # priority order; sites after the 3rd ok one do not count (cached leftovers)
            if sum(x.status == "ok" for x in attempts) >= want:
                break
            if (a := store.get_any(b.id, STAGE_PREFIX + s, VERSION, SiteAttempt)) is not None:
                attempts.append(a)
        fix_slots(attempts, store, want)
        oc = book_outcome(b, attempts, site_list, want, edition_confirmed(store, attempts, want))
        outcomes.append(oc)
        for a in attempts:
            rows.append({"book_id": b.id, "author": b.author, "title": b.title[:80], "isbn": b.isbn,
                         "site": a.site, "status": a.status, "price": a.price, "currency": a.currency,
                         "visible_price": a.visible_price, "condition": a.condition, "offers_seen": a.offers_seen,
                         "offers_ok": a.offers_ok, "cover_inliers": "" if a.cover_inliers is None else a.cover_inliers,
                         "screenshot": a.failed_screenshots[-1] if a.status == "exception" and a.failed_screenshots else a.screenshot,
                         "url": a.url, "checks_failed": ",".join(k for k, v in a.checks.items() if not v),
                         "notes": " | ".join(a.notes), "error": a.error, "rejected": " | ".join(a.rejected[:3]),
                         "captchas": a.captchas, "seconds": a.seconds})
        for s in oc["not_needed"]:
            rows.append({"book_id": b.id, "author": b.author, "title": b.title[:80], "isbn": b.isbn, "site": s,
                         "status": "not_needed" if len(oc["ok"]) >= want else "not_tried"})
    # screens/ holds exactly the priced screenshots. Any other capture there (a 4th/5th ok site from an
    # earlier run, or a redone attempt) moves to unused/, and the cached attempt follows it.
    live = {Path(r.get("screenshot", "")).name for r in rows if r.get("status") == "ok"}
    from .stages.batch import known_books, used_attempts
    live |= {Path(a.screenshot).name for _, a in used_attempts(store, known_books(store), site_list, want)}
    _move_unused(store, out, live)
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with atomic_path(out / "attempts.csv") as tmp, tmp.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    with atomic_path(out / "books.csv") as tmp, tmp.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["book_id", "outcome", "book_status", "edition_confirmed", "author", "title", "year", "isbn",
                    "price1", "price2", "price3", "screenshots", "pending_sites", "cover", "notes"])
        for oc in outcomes:
            b, ok = oc["book"], oc["ok"][:want]
            prices = [f"{a.price} {a.currency} ({a.site})" for a in ok] + [""] * (want - len(ok))
            w.writerow([b.id, oc["outcome"], b.status, oc["confirmed"], b.author, b.title, f"{b.year or ''}{'' if b.year_certain else '?'}",
                        b.isbn, *prices, " ".join(Path(a.screenshot).name for a in ok),
                        " ".join(f"{a.site}:{a.status}" for a in oc["pending"]), cover_summary(ok), "; ".join(oc["notes"])])
    with atomic_path(out / "exceptions.csv") as tmp, tmp.open("w", newline="") as f:  # prices rejected by the visual audit
        w = csv.writer(f)
        w.writerow(["book_id", "author", "title", "site", "price", "currency", "url", "screenshot", "reason"])
        for r in rows:
            if r["status"] == "exception":
                w.writerow([r["book_id"], r["author"], r["title"], r["site"], r["price"], r["currency"], r["url"],
                            r["screenshot"], r["notes"]])
    att = [r for r in rows if r["status"] in ("ok", "none", "blocked", "error", "exception")]
    summary = {"books": len(books), "outcomes": dict(Counter(o["outcome"] for o in outcomes)),
               "prices_filled": sum(min(len(o["ok"]), want) for o in outcomes),
               "attempts": dict(Counter(r["status"] for r in att)),
               "per_site": {s: dict(Counter(r["status"] for r in att if r["site"] == s)) for s in site_list},
               "captchas": sum(r.get("captchas", 0) or 0 for r in att),
               "blocked_or_error": [f"{r['book_id']} {r['site']} {r['status']}: {r.get('error', '')[:80]}"
                                    for r in att if r["status"] in ("blocked", "error")]}
    write_text(out / "summary.json", json.dumps(summary, indent=1, ensure_ascii=False))
    from .stages.index import write_index
    if bp:
        write_index(cfg, store, site_list, want, books=all_books, out=bp.root, readme=False)
    else:
        write_index(cfg, store, site_list, want)
    return summary


def _move_unused(store, out: Path, live: set[str]) -> None:
    from .models import SiteAttempt
    from .stages.offers import STAGE_PREFIX, VERSION
    unused = out / "unused"
    moved = {}
    for f in sorted((out / "screens").glob("*.jpg")):
        if f.name not in live:
            unused.mkdir(parents=True, exist_ok=True)
            f.rename(unused / f.name)
            moved[f.name] = unused / f.name
    if not moved:
        return
    for item_id, stage, a in store.iter_stage_prefix(STAGE_PREFIX, VERSION, SiteAttempt):
        p = Path(a.screenshot)
        if a.status == "ok" and p.name in moved and p.parent.name == "screens":
            a.screenshot = str(moved[p.name])
            store.put(item_id, stage, VERSION, a, status=a.status)


@app.command()
def index(batch: str = typer.Option("", help="write batches/BATCH/index.html for that batch's books")):
    """Rebuild index.html: every book with its photos, identification, each site's attempt, price, screenshot
    and raw pages (offline). Without --batch: output/index.html + output/README.md for the current book list."""
    from .layout import batch_paths
    from .stages.batch import load_books
    from .stages.index import write_index
    cfg, store = _ctx()
    sites, want = _sites(cfg, ""), int(cfg.section("offers").get("prices_per_book", 3))
    if batch:
        books = load_books(store, batch)
        if books is None:
            raise typer.BadParameter(f"batch {batch!r} has no books yet: run `wtb identify {batch}` first")
        typer.echo(write_index(cfg, store, sites, want, books=books, out=batch_paths(cfg, batch).root, readme=False))
    else:
        typer.echo(write_index(cfg, store, sites, want))


proof_app = typer.Typer(no_args_is_help=True, help="Proof sheet: every price -> its screenshot -> same book, same price.")
app.add_typer(proof_app, name="proof")
PROOF_XLSX = OFFERS_OUT / "proof.xlsx"


@proof_app.command("build")
def proof_build(path: Path = PROOF_XLSX):
    """Check every priced screenshot offline (outline in the pixels, OCR of the price and title, link and file
    name) and write output/offers/proof.xlsx; then read the workbook back and follow every price link.
    For a batch, `wtb capture BATCH` builds batches/BATCH/2-capture/proof.xlsx."""
    cfg, store = _ctx()
    _proof_build(cfg, store, _priced_books(store), path)


def _proof_build(cfg, store, books, path: Path) -> int:
    """Returns the number of rows needing a human look (plus wrong links)."""
    from .stages.offers import book_outcome, edition_confirmed
    from .stages.proof import collect, readback, run_proofs, write_workbook
    from .stages.index import book_attempts
    sites, want = _sites(cfg, ""), int(cfg.section("offers").get("prices_per_book", 3))
    rows = collect(store, books, sites, want, path.parent / "screens")
    run_proofs(store, rows, log=typer.echo)
    notes = {}
    for b in books:
        atts = [a for _, a, _ in book_attempts(store, b, sites, want) if a is not None]
        notes[b.id] = "; ".join(book_outcome(b, atts, sites, want, edition_confirmed(store, atts, want))["notes"])
    write_workbook(store, books, rows, books, path, notes)
    problems = readback(path, store, rows)
    bad = [r for r in rows if r.issues]
    typer.echo(f"{path}: {len(rows)} prices; links followed back from the workbook: "
               f"{len(rows) - len(problems)} ok, {len(problems)} wrong; rows needing a human look: {len(bad)}")
    for p in problems:
        typer.echo(f"  LINK {p}")
    for r in bad:
        typer.echo(f"  CHECK {r.n}. {r.book.title[:50]} · {r.a.site} · ціна {r.col}: {'; '.join(r.issues)}")
    return len(bad) + len(problems)


@proof_app.command("import")
def proof_import(path: Path = PROOF_XLSX):
    """Read `Ваш висновок` from proof.xlsx and cache every verdict. "✓ ..." / "так" / "ok" accepts a price;
    "✗ ..." / "x" / "ні ..." makes it an exception (never priced); any other text stops the import with nothing
    recorded. A book whose prices are all accepted counts as edition-confirmed: its note "видання не
    підтверджено" goes. Empty verdicts are left as they are."""
    cfg, store = _ctx()
    _import_verdicts(store, path)
    typer.echo("run `wtb offers-report` then `wtb proof build` to refresh")


def _import_verdicts(store, path: Path, logs_dir: Path = LOGS_OUT) -> tuple[int, int, int]:
    """(accepted, rejected, empty) verdict counts of the proof sheet; verdicts cached, a rejection -> price
    exception. The whole sheet is checked first: one unreadable verdict and nothing is recorded."""
    from datetime import datetime, timezone
    from openpyxl import load_workbook
    from .models import PriceVerdict, SiteAttempt, verdict_kind, verdict_reason
    from .stages.offers import STAGE_PREFIX, VERDICT_PREFIX, VERDICT_VERSION, VERSION
    ws = load_workbook(path)["Перевірка цін"]
    head = [c.value for c in ws[1]]
    iv, ic, ib, isite = (head.index(k) for k in ("Ваш висновок", "коментар", "book_id", "site"))
    filled, unclear = [], []
    n_empty = 0
    for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        v, note = str(row[iv] or "").strip(), str(row[ic] or "").strip()
        if not v:
            n_empty += 1
        elif verdict_kind(v) is None:
            unclear.append(f"  row {i} ({row[ib]} {row[isite]}): {v!r}")
        else:
            filled.append((row, v, note))
    if unclear:
        typer.echo(f"{len(unclear)} verdicts are neither accept nor reject (nothing recorded). Use the dropdown: "
                   "\"✓ так\" accepts; \"✗ ...\" rejects (also accepted: так / ok; x / ні / no + a reason):")
        for x in unclear:
            typer.echo(x)
        raise typer.Exit(1)
    n_ok = n_bad = 0
    for row, v, note in filled:
        a = store.get_any(row[ib], STAGE_PREFIX + row[isite], VERSION, SiteAttempt)
        if a is None:
            raise typer.BadParameter(f"no attempt for {row[ib]} on {row[isite]}")
        pv = PriceVerdict(book_id=a.book_id, site=a.site, verdict=v, comment=note, price=a.price,
                          currency=a.currency, url=a.url, decided_at=datetime.now(timezone.utc))
        store.put(a.book_id, VERDICT_PREFIX + a.site, VERDICT_VERSION, pv)
        if not pv.accepted:
            n_bad += 1
            if a.status == "ok":  # already an exception on a repeated import: nothing to do
                _price_exception(store, a.book_id, a.site, f"proof sheet: {verdict_reason(v)} {note}".strip(),
                                 logs_dir)
            continue
        n_ok += 1
    typer.echo(f"accepted {n_ok}, rejected {n_bad}, no verdict {n_empty}")
    return n_ok, n_bad, n_empty


def _priced_screens(store, cfg) -> list[Path]:
    """The screenshots the catalogue links to (E-G of every priced book), in catalogue order."""
    from .stages.index import book_attempts
    sites, want = _sites(cfg, ""), int(cfg.section("offers").get("prices_per_book", 3))
    return [Path(a.screenshot) for b in _priced_books(store)
            for _, a, role in book_attempts(store, b, sites, want) if role == "used"]


def _consent(store, key: str, question: str) -> bool:
    """Ask the owner once (CLAUDE.md: first Drive upload, any Drive sharing change); the answer is cached."""
    from datetime import datetime, timezone
    from .stages.upload import CONSENT_STAGE
    got = store.get_json(key, CONSENT_STAGE, 1)
    if got:
        typer.echo(f"{key}: approved {got['approved_at']}")
        return True
    if not typer.confirm(question, default=False):
        return False
    store.put_json(key, CONSENT_STAGE, 1, {"approved_at": datetime.now(timezone.utc).isoformat(), "question": question})
    return True


@app.command()
def upload(limit: int = typer.Option(0, help="upload only the first N pending screenshots (0 = all)"),
           share: bool = typer.Option(True, help="give every uploaded file 'anyone with the link can view'"),
           check: int = typer.Option(5, help="open N random shared links with no Google session afterwards")):
    """Stage 7: the priced screenshots -> the Drive folder shared with the owner (rclone remote, see
    config [upload]); each file keyed by sha256, shared by link. Asks before the first upload and before
    sharing. Live, resumable."""
    import random
    from .stages import upload as up
    cfg, store = _ctx()
    ucfg = cfg.section("upload")
    drive = up.Rclone(ucfg.get("remote", "wtb"))
    files = _priced_screens(store, cfg)
    missing = [p for p in files if not p.exists()]
    if missing:
        raise typer.BadParameter(f"{len(missing)} screenshots missing, e.g. {missing[0]}")
    todo, done = up.pending(store, files)
    todo = todo[:limit] if limit else todo
    log = _run_logger("upload")
    log(f"{len(files)} priced screenshots: {done} already in Drive, {len(todo)} to upload (rclone remote {drive.path()})")
    if todo and not _consent(store, "drive-upload", f"Upload {len(todo)} screenshots to the Drive folder shared "
                             f"with you, subfolder {ucfg.get('folder', '')!r}?"):
        raise typer.Exit(1)
    chosen = [p for p, _ in todo]
    targets = chosen if limit else files
    if share and (chosen or up.unshared(store, targets)) and not _consent(
            store, "drive-share", "Give every uploaded screenshot 'anyone with the link can view' "
                                  "(the shared folder itself is not changed)?"):
        share = False
    res = up.upload(store, drive, chosen if limit else files, ucfg.get("folder", "WhatTheBook screenshots {date}"),
                    share, log)
    log(f"folder {res.folder!r} ({res.folder_id}): uploaded {len(res.uploaded)}, already there {len(res.adopted)}, "
        f"cached {res.cached}, shared {len(res.shared)}, problems {len(res.problems)}")
    for p in res.problems:
        log(f"  PROBLEM {p}")
    shared = [d for p in files if (d := up.drive_file(store, p)) and d.shared]
    for d in random.sample(shared, min(check, len(shared))):
        perms = up.is_anyone_reader(drive.permissions(res.folder, d.name)) if res.folder else None
        ok, why = up.check_public(d.web_view_link)
        log(f"  check {d.name}: {'opens' if ok else 'FAILS'} without sign-in ({why}); "
            f"anyone-with-link permission: {perms}")
    if res.problems:
        raise typer.Exit(1)


@app.command()
def export(out: Path | None = None, local_ok: bool = typer.Option(False, help="allow links to local files")):
    """Stage 8: output/catalogue.xlsx (Каталог, нема пропозицій, перевірка, винятки, meta), then re-open it and
    check every price cell: number = visible price, currency format, link to its Drive file. Offline."""
    from importlib.metadata import version
    from .stages import export as ex
    from .stages.upload import FOLDER_ITEM, FOLDER_STAGE, VERSION as UP_VERSION
    cfg, store = _ctx()
    out = out or cfg.root / cfg.section("export").get("path", "output/catalogue.xlsx")
    folder = (store.get_json(FOLDER_ITEM, FOLDER_STAGE, UP_VERSION) or {}).get("name", "")
    rows = ex.export(store, _sites(cfg, ""), int(cfg.section("offers").get("prices_per_book", 3)), out, folder,
                     version("whatthebook"))
    from collections import Counter
    prices = [p for r in rows for p in r.prices]
    typer.echo(f"{out}: {dict(Counter(r.sheet for r in rows))}; {len(prices)} prices, "
               f"{sum(p.on_drive for p in prices)} linked to Drive")
    problems = ex.check_workbook(out, store, rows, require_drive=not local_ok)
    typer.echo(f"check: {len(problems)} problems")
    for p in problems[:40]:
        typer.echo(f"  {p}")
    if problems:
        raise typer.Exit(1)


qa_app = typer.Typer(no_args_is_help=True, help="Quality checks on outputs.")
app.add_typer(qa_app, name="qa")


@qa_app.command("sample")
def qa_sample(n: int = 24, seed: int = 0, src: Path = OFFERS_OUT / "screens", out: Path = OFFERS_OUT / "qa",
              batch: str = typer.Option("", help="sample batches/BATCH/2-capture/screens into 2-capture/qa/")):
    """Contact sheets of random screenshots (6 per sheet) for a quick human look."""
    import random
    from PIL import Image, ImageDraw, ImageFont
    if batch:
        from .layout import batch_paths
        bp = batch_paths(config_mod.load(), batch)
        src, out = bp.screens, bp.capture / "qa"
    files = sorted(src.glob("*.jpg"))
    rnd = random.Random(seed or None)
    pick = sorted(rnd.sample(files, min(n, len(files))))
    out.mkdir(parents=True, exist_ok=True)
    W, H = 960, 667
    font = ImageFont.load_default(size=20)
    for k in range(0, len(pick), 6):
        sheet = Image.new("RGB", (2 * W, 3 * (H + 28)), "white")
        draw = ImageDraw.Draw(sheet)
        for j, f in enumerate(pick[k:k + 6]):
            im = Image.open(f)
            im.thumbnail((W, H))
            x, y = (j % 2) * W, (j // 2) * (H + 28)
            sheet.paste(im, (x, y + 26))
            draw.text((x + 4, y + 2), f.name, fill="red", font=font)
        path = out / f"qa_sheet_{k // 6 + 1:02d}.jpg"
        sheet.save(path, quality=85)
        typer.echo(str(path))


@app.command("eval-identify")
def eval_identify(src: Path, groundtruth: Path = Path("tests/groundtruth.yaml"),
                  out: Path = Path("output/spikes/m1"), offline: bool = False,
                  method: str = typer.Option("rules", help="claim extractor: rules | aimode | haiku | v1"),
                  lens_variant: str = typer.Option("en", help="Lens cache variant: 'en' (default query), 'uk', or '' (image only)")):
    """Measure identification against the ground-truth set and write results.csv + summary.json."""
    import json
    from .evaluate import evaluate
    cfg, store, evs, pairs, missing = _identify(src, groundtruth, offline, method, lens_variant)
    books = [b for b, _ in pairs]
    lens_rows = [e.lens for e in evs]
    extra = {"method": method, "lens_variant": lens_variant, "photos": len(evs), "missing_lens": missing,
             "captchas": sum(r.captchas for r in lens_rows),
             "lens_seconds_mean": round(sum(r.seconds for r in lens_rows) / max(1, len(lens_rows)), 1)}
    res = evaluate(books, groundtruth, out, extra)
    write_text(out / "summary.json", json.dumps(res["summary"], indent=1, ensure_ascii=False))
    write_text(out / "books.json", json.dumps([b.model_dump(mode="json") for b in books], indent=1, ensure_ascii=False))
    typer.echo(json.dumps(res["summary"], indent=1, ensure_ascii=False))


@app.command("spike-screens")
def spike_screens(books_file: Path = Path("tests/m2_books.yaml"), out: Path = Path("output/spikes/m2"),
                  sites: str = typer.Option("abebooks,amazon,ebay,worldofbooks,thriftbooks"),
                  only: str = typer.Option("", help="comma-separated book keys")):
    """M2 spike: cheapest used offer per site for each book, cleaned screenshot + automatic checks."""
    from .browser import open_browser
    from .sites.base import SpikeBook
    from .stages.capture import capture_site, write_csv
    cfg, _ = _ctx()
    books = [SpikeBook(**b) for b in yaml.safe_load(books_file.read_text())["books"]]
    if only:
        books = [b for b in books if b.key in only.split(",")]
    out.mkdir(parents=True, exist_ok=True)
    raw = cfg.work_dir / "raw" / "sites"
    raw.mkdir(parents=True, exist_ok=True)
    rows = []
    with open_browser(cfg) as br:
        for b in books:
            for slot, s in enumerate(sites.split(","), 1):
                r = capture_site(br, s, b, out, slot, raw)
                rows.append(r)
                write_csv(rows, out / "checks.csv")
                typer.echo(f"{b.key:9} {r['site']:15} {r['status']:13} {r['price']} {r['currency']} "
                           f"cond={r['condition'][:20]!r} seen={r['offers_seen']} ok={r['offers_ok']} "
                           f"view[p={r['price_in_view']} t={r['title_in_view']} l={r['logo_in_view']} "
                           f"o={r['no_overlay']} c={r['no_captcha']} e={r.get('edition_ok', '')}] {r['rejected_examples'][:120]}")


from . import cli_batch  # noqa: E402,F401  (registers identify/confirm/capture/status/batch on `app`)

if __name__ == "__main__":
    app()
