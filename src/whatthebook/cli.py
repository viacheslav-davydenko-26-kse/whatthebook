"""`wtb` command line. Stages are added milestone by milestone (see docs/status.md)."""

from __future__ import annotations

from pathlib import Path

import typer
import yaml

from . import config as config_mod
from .store import Store

app = typer.Typer(no_args_is_help=True, add_completion=False)

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp"}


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
    with open_browser(cfg) as br:
        for i, p in enumerate(photos, 1):
            r = run_lens(p, br, cfg, store, redo=redo, variant=variant, query_text=query)
            typer.echo(f"[{i}/{len(photos)}] {p.name}: {r.status} {r.seconds}s "
                       f"matches={len(r.matches)} isbns={len(r.isbns)} captchas={r.captchas} "
                       f"ai={'yes' if r.ai_overview else 'no'} {r.error}", )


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


def _identify(src: Path, groundtruth: Path | None, offline: bool, method: str = "rules",
              lens_variant: str = "", keep_missing: bool = False):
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
    for path in _photo_paths(src, names):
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


@app.command()
def identify(src: Path, groundtruth: Path | None = typer.Option(None), offline: bool = False,
             method: str = typer.Option("rules", help="claim extractor: rules | aimode | haiku | v1"),
             lens_variant: str = typer.Option("en", help="Lens cache variant: 'en' (default query), 'uk', or ''")):
    """Stages 2-3: candidates + resolve from cached Lens results."""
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
    cfg, store, evs, pairs, missing = _identify(src, None, offline, "rules", "en", keep_missing=True)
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
    with (out / "books.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["book_id", "status", "confidence", "author", "title", "volumes", "language",
                    "publisher", "year", "year_certain", "isbn", "photos", "reasons"])
        for b in books:
            w.writerow([b.id, b.status, b.confidence, b.author, b.title, b.volumes, b.language, b.publisher,
                        b.year or "", b.year_certain, b.isbn, " ".join(b.photo_names), " | ".join(b.reasons)])
    (out / "books.json").write_text(json.dumps([b.model_dump(mode="json") for b in books], indent=1,
                                               ensure_ascii=False))
    with (out / "exceptions.csv").open("w", newline="") as f:  # kept out of pricing (owner, 2026-11-26)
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
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    return summary


@app.command()
def resolve(src: Path, offline: bool = False, out: Path = Path("output/m3")):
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
    _write_books_report(pairs, Path("output/m3"))


@app.command()
def run(src: Path, offline: bool = False, out: Path = Path("output/m3")):
    """Full pipeline so far (M3): ingest -> lens -> candidates -> resolve -> review export. Resumable."""
    import json
    from .stages.ingest import ingest as run_ingest
    from .stages.review import export_review
    cfg, store = _ctx()
    photos = run_ingest(_photo_paths(src), cfg, store)
    typer.echo(f"ingested {len(photos)} photos")
    if not offline:
        from .browser import open_browser
        from .stages.lens import run_lens
        query = cfg.section("identify").get("lens_query", "")
        with open_browser(cfg) as br:
            for i, p in enumerate(photos, 1):
                r = run_lens(p, br, cfg, store, variant="en" if query else "", query_text=query)
                typer.echo(f"[{i}/{len(photos)}] lens {p.name}: {r.status} {r.error}")
    cfg, store, pairs, _ = _resolve_all_photos(src, offline)
    typer.echo(json.dumps(_write_books_report(pairs, out), indent=1, ensure_ascii=False))
    items = [(b, g) for b, g in pairs if b.status == "pending_review"]
    typer.echo(f"{export_review(items, cfg.work_dir / 'review.xlsx')} books to review -> work/review.xlsx")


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
    (out / "summary.json").write_text(json.dumps(res["summary"], indent=1, ensure_ascii=False))
    (out / "books.json").write_text(json.dumps([b.model_dump(mode="json") for b in books], indent=1, ensure_ascii=False))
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


if __name__ == "__main__":
    app()
