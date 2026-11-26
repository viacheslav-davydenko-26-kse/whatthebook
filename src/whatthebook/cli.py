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
              lens_variant: str = ""):
    from .biblio.googlebooks import GoogleBooks
    from .biblio.http import CachedJSON
    from .biblio.openlibrary import OpenLibrary
    from .models import LensResult, Photo
    from .stages import candidates as cand_stage
    from .stages import ingest as ingest_stage
    from .stages import lens as lens_stage
    from .stages.resolve import evaluate_photo, resolve_all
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
    books = resolve_all(evs, cfg.section("identify"))
    return cfg, store, evs, books, missing


@app.command()
def identify(src: Path, groundtruth: Path | None = typer.Option(None), offline: bool = False,
             method: str = typer.Option("rules", help="claim extractor: rules | aimode | haiku | v1"),
             lens_variant: str = typer.Option("en", help="Lens cache variant: 'en' (default query), 'uk', or ''")):
    """Stages 2-3: candidates + resolve from cached Lens results."""
    cfg, store, evs, books, missing = _identify(src, groundtruth, offline, method, lens_variant)
    for b in books:
        store.put(b.id, "resolve", 1, b)
        typer.echo(f"{b.status:15} {b.confidence:.2f}  {b.author} · {b.title} · {b.language} · "
                   f"{b.publisher} · {b.year}{'' if b.year_certain else '?'}  [{', '.join(b.photo_names)}]")
    if missing:
        typer.echo(f"missing lens results: {missing}")


@app.command("eval-identify")
def eval_identify(src: Path, groundtruth: Path = Path("tests/groundtruth.yaml"),
                  out: Path = Path("output/spikes/m1"), offline: bool = False,
                  method: str = typer.Option("rules", help="claim extractor: rules | aimode | haiku | v1"),
                  lens_variant: str = typer.Option("en", help="Lens cache variant: 'en' (default query), 'uk', or '' (image only)")):
    """Measure identification against the ground-truth set and write results.csv + summary.json."""
    import json
    from .evaluate import evaluate
    cfg, store, evs, books, missing = _identify(src, groundtruth, offline, method, lens_variant)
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
