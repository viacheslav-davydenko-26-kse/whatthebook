"""The batch flow (M7): `batches/<batch>/photos/` → identify → confirm → capture → confirm (→ report, publish).

    wtb identify BATCH            stages 0-4; writes the gate sheet with every book
    wtb confirm identify BATCH    reads the sheet; every book needs an action; asks; records gate 2.1
    wtb capture BATCH             needs gate 2.1; prices + screenshots (stages 5-6), then the proof sheet
    wtb confirm capture BATCH     reads the proof verdicts; every price needs one; asks; records gate 2.2
    wtb report BATCH              needs gate 2.2; the self-contained folder reports/BATCH_DATE/ + .zip, checked
    wtb confirm report BATCH      re-checks the newest report folder; asks; records gate 'report'
    wtb publish BATCH             needs gate 'report'; Drive folder BATCH/: screenshots/ + table-online.xlsx (asks)
    wtb report-check DIR          the link and sha256 check of a report folder at any path (e.g. an unzipped copy)
    wtb status BATCH              which gates are done, stale or pending, and the next command
    wtb batch adopt NAME --from DIR   copy an existing photo folder into batches/NAME/photos/ (the cache is reused)
    wtb batch migrate             move files of the pre-2026-12-08 layout (inbox/, work/batches/, output/offers/,
                                  reports/) into batches/<batch>/

Every file of a batch is in batches/<batch>/ (layout.py, and its README.md). Every command can be killed and
run again. A gate is recorded only after the owner answers yes."""

from __future__ import annotations

import json
import shutil
from collections import Counter
from pathlib import Path

import typer

from .cli import (BOOKS_STAGE, BOOKS_VERSION, _ctx, _import_verdicts, _lens_photos, _offers_report, _photo_paths,
                  _proof_build, _resolve_all_photos, _run_logger, _run_offers, _sites, _write_books_report, app)
from .fsutil import write_text
from .layout import batch_paths
from .layout import readme as batch_readme
from .stages import batch as bt

batch_app = typer.Typer(no_args_is_help=True, help="Batches: one folder per batch, batches/<name>/ (photos in "
                                                   "batches/<name>/photos/).")
app.add_typer(batch_app, name="batch")
confirm_app = typer.Typer(no_args_is_help=True, help="Confirmation gates of a batch (asks before recording).")
app.add_typer(confirm_app, name="confirm")

STATUS_ORDER = {"exception": 0, "pending_review": 1, "rejected": 2, "accepted": 3, "auto_flagged": 4, "auto": 5}
GATE_HELP = [
    "Gate 2.1: check every book before the price search. One row per book.",
    "action: accept = the proposed book is right; override = fill in the corrected fields (author, title, …);",
    "reject = not a book / not wanted; exception = keep out of pricing (sets, journals, unclear), research by hand;",
    "add = a book the program missed: a new row with photos, author and title, book_id empty.",
    "Rows on top need your decision (action empty). Rows the program is sure about come pre-filled with 'accept';",
    "earlier decisions come back as you made them. Every row needs an action, then save and run",
    "    uv run wtb confirm identify <batch>",
    "An 'accept' on an auto_flagged row keeps the note 'видання не підтверджено' until the proof sheet "
    "confirms the edition.",
]


def _folder(cfg, batch: str) -> Path:
    bt.check_name(batch)
    folder = batch_paths(cfg, batch).photos
    if not folder.is_dir():
        if (cfg.legacy_inbox_dir / batch).is_dir():
            raise typer.BadParameter(f"{batch!r} is still in the old layout ({cfg.legacy_inbox_dir / batch}): "
                                     f"run `wtb batch migrate` first")
        raise typer.BadParameter(f"{folder} does not exist: put the batch's photos in it first")
    if not _photo_paths(folder):
        raise typer.BadParameter(f"{folder} has no photos (.jpg/.jpeg/.png/.webp)")
    return folder


def _books(store, batch: str):
    books = bt.load_books(store, batch)
    if books is None:
        raise typer.BadParameter(f"batch {batch!r} has no books yet: run `wtb identify {batch}` first")
    return books


def gate_sheet_path(cfg, batch: str) -> Path:
    return batch_paths(cfg, batch).gate_sheet


def proof_path(cfg, batch: str) -> Path:
    return batch_paths(cfg, batch).proof_sheet  # next to screens/: its links are relative to 2-capture/


def _want(cfg) -> int:
    return int(cfg.section("offers").get("prices_per_book", 3))


def _activate(store, books) -> None:
    """Make the batch the current book list (`_all`) that offers-report, index, proof and export read."""
    store.put_json("_all", BOOKS_STAGE, BOOKS_VERSION, [b.model_dump(mode="json") for b in books])


def _ask(question: str) -> bool:
    """y/N from the owner. With no terminal to answer from (e.g. a `!` command in Claude Code, a pipe that
    ends), it says so instead of a bare "Aborted." Nothing is recorded either way unless the answer is yes."""
    try:
        return typer.confirm(question, default=False)
    except typer.Abort:
        typer.echo("\nno answer (no interactive terminal): nothing recorded. Run it in a terminal, or answer "
                   "explicitly: echo y | uv run wtb ...")
        raise typer.Exit(1)


def _fail(e: Exception):
    typer.echo(f"STOP: {e}")
    raise typer.Exit(1)


# --- batch ------------------------------------------------------------------------------------------

@batch_app.command("adopt")
def batch_adopt(name: str, src: Path = typer.Option(..., "--from", help="an existing folder of photos")):
    """Copy the photos of `src` into batches/NAME/photos/ and register the batch. Photos are keyed by their bytes,
    so every cached Lens result, lookup, decision, price and upload is reused: nothing is re-run."""
    cfg, store = _ctx()
    bt.check_name(name)
    dst = batch_paths(cfg, name).photos
    dst.mkdir(parents=True, exist_ok=True)
    copied = same = 0
    for p in _photo_paths(src):
        t = dst / p.name
        if t.exists():
            if bt.file_id(t) != bt.file_id(p):
                raise typer.BadParameter(f"{t} exists with other bytes: not overwritten")
            same += 1
            continue
        tmp = t.with_name(f".{t.name}.part")
        shutil.copy2(p, tmp)
        tmp.replace(t)
        copied += 1
    bt.register(store, name, dst)
    typer.echo(f"batch {name!r}: {copied} photos copied, {same} already there -> {dst}")
    _write_readme(cfg, store, name)
    typer.echo(f"next: uv run wtb identify {name}")


@batch_app.command("list")
def batch_list():
    """Every registered batch with its photo count and gates."""
    cfg, store = _ctx()
    for r in bt.all_batches(store):
        gates = ", ".join(f"{g}: {(bt.gate(store, r['name'], g) or {}).get('confirmed_at', '-')[:16]}"
                          for g in bt.GATES)
        typer.echo(f"{r['name']:20} {len(r.get('photos', {})):4} photos with IDs  {gates}")


def _other_wtb_runs() -> list[str]:
    """Command lines of other running `wtb` processes (a live capture still writes into the old folders)."""
    import os
    out = []
    for d in Path("/proc").glob("[0-9]*"):
        if d.name == str(os.getpid()) or d.name == str(os.getppid()):
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except OSError:
            continue
        if "/wtb " in f"{cmd} " or cmd.startswith("wtb ") or " wtb " in f" {cmd} ":
            if "batch migrate" not in cmd:
                out.append(f"{d.name}: {cmd[:120]}")
    return out


@batch_app.command("migrate")
def batch_migrate(dry_run: bool = typer.Option(False, "--dry-run", help="only print what would move")):
    """Move every batch's files from the old layout (inbox/, work/batches/, output/offers/, reports/) into
    batches/<batch>/ and rewrite the cached paths. Backs up work/state.db first; gates stay confirmed; a
    second run does nothing. Refuses while another wtb command runs."""
    import sqlite3
    from datetime import datetime
    from .cli import OFFERS_OUT
    from .stages import migrate as mg
    cfg, store = _ctx()
    pl = mg.plan(cfg, store, OFFERS_OUT)
    by_kind = Counter(("screenshot" if dst.parent.name in mg.SHOT_DIRS else
                       "proof image" if dst.parent.name == "proof" else
                       "photo" if dst.parent.name == "photos" else
                       "report" if dst.parent.name == "3-report" else "file") for _, dst in pl.moves + pl.copies)
    typer.echo(f"to move: {len(pl.moves)} ({', '.join(f'{k} {v}' for k, v in sorted(by_kind.items())) or 'nothing'}); "
               f"photos copied from outside inbox/: {len(pl.copies)}; cached paths rewritten: "
               f"{len(pl.attempts)} site attempts, {len(pl.photos)} photos, {len(pl.folders)} batch folders")
    for x in pl.skipped:
        typer.echo(f"  skip {x}")
    if dry_run:
        for src, dst in (pl.moves + pl.copies)[:15]:
            typer.echo(f"  {src} -> {dst}")
        return
    if not (pl.moves or pl.copies or pl.attempts or pl.photos or pl.folders):
        typer.echo("nothing to migrate")
    else:
        if others := _other_wtb_runs():
            _fail(ValueError("another wtb command is running (it may still write into the old folders): "
                             + "; ".join(others) + ". Run this again after it ends"))
        bak = cfg.work_dir / f"state.db.bak-{datetime.now():%Y-%m-%d-%H%M}-before-batch-layout"
        with sqlite3.connect(bak) as dst:
            store.db.backup(dst)
        typer.echo(f"backup: {bak}")
        mg.apply(pl, cfg, store)
        typer.echo(f"moved {len(pl.moves)}, copied {len(pl.copies)}")
    sites, want = _sites(cfg, ""), _want(cfg)
    from .stages.index import write_index
    for reg in bt.all_batches(store):
        name, bp = reg["name"], batch_paths(cfg, reg["name"])
        books = bt.load_books(store, name)
        if books is None:
            typer.echo(f"  {name}: no books yet")
            _write_readme(cfg, store, name)
            continue
        if not (bp.identify / "books.csv").exists():
            _write_books_report([(b, []) for b in books], bp.identify)
        if bt.gate(store, name, "identify"):
            _offers_report(cfg, store, sites, want, bp)
        else:
            write_index(cfg, store, sites, want, books=books, out=bp.root, readme=False)
        _write_readme(cfg, store, name)
        lines, nxt = _status(cfg, store, name)
        typer.echo(f"  {name}: {bp.root} ({'; '.join(x.split()[1] + ' ' + x.split()[2] for x in lines[:3])}); "
                   f"next: {nxt}")


# --- gate 2.1 ---------------------------------------------------------------------------------------

@app.command("identify")
def identify_batch(batch: str, offline: bool = typer.Option(False, help="cached Lens and lookups only")):
    """Stages 0-4 for batches/BATCH/photos/: ingest, Lens (only photos not cached; the browser opens only then),
    lookups, scoring, grouping. Writes the gate sheet batches/BATCH/1-identify/review.xlsx with every book."""
    from .models import ReviewDecision
    from .stages import review as rv
    from .stages.ingest import ingest as run_ingest
    cfg, store = _ctx()
    bp = batch_paths(cfg, batch)
    folder = _folder(cfg, batch)
    bt.register(store, batch, folder)
    photos = run_ingest(_photo_paths(folder), cfg, store)
    typer.echo(f"ingested {len(photos)} photos from {folder}")
    if not offline:
        _lens_photos(cfg, store, photos, bp.logs)
    cfg, store, pairs, missing = _resolve_all_photos(folder, offline)
    books = [b for b, _ in pairs]
    bt.save_books(store, batch, books)
    summary = _write_books_report(pairs, bp.identify)
    prefill = {}
    for b in books:
        d = store.get(b.id, rv.STAGE, rv.VERSION, ReviewDecision)
        if d is not None:
            prefill[b.id] = rv.decision_prefill(d)
        elif b.status in rv.AUTO_STATUSES:
            prefill[b.id] = {"action": "accept"}
    items = sorted(pairs, key=lambda bg: STATUS_ORDER.get(bg[0].status, 9))
    sheet = gate_sheet_path(cfg, batch)
    rv.export_review(items, sheet, prefill, GATE_HELP)
    todo = sum(1 for b in books if b.id not in prefill)
    typer.echo(f"{len(books)} books from {summary['photos_covered']} photos: {summary['status']}")
    if summary["lens_failed"]:
        typer.echo(f"Lens failed for: {', '.join(summary['lens_failed'])} (their rows need a decision)")
    typer.echo(f"gate sheet: {sheet} ({len(items)} rows, {todo} need your decision, "
               f"{len(prefill)} pre-filled)")
    state = bt.gate_state(store, batch, "identify", bt.identify_fingerprint(books))
    if state == "done":
        typer.echo("gate 2.1 already confirmed for exactly these books")
    _write_readme(cfg, store, batch)
    typer.echo(f"next: fill in the sheet, save it, then: uv run wtb confirm identify {batch}")


@confirm_app.command("identify")
def confirm_identify(batch: str, path: Path | None = typer.Option(None, help="the gate sheet (default: "
                                                                          "batches/BATCH/1-identify/review.xlsx)")):
    """Gate 2.1: import the gate sheet (every book must have an action), show the final split, ask, record."""
    from .stages.ingest import ingest as run_ingest
    from .stages.offers import PRICED_STATUSES
    from .stages.review import import_gate_sheet
    cfg, store = _ctx()
    folder = _folder(cfg, batch)
    books = _books(store, batch)
    path = path or gate_sheet_path(cfg, batch)
    if not path.exists():
        raise typer.BadParameter(f"{path} not found: run `wtb identify {batch}` first")
    try:
        res = import_gate_sheet(path, store, books)
    except ValueError as e:
        _fail(e)
    if res.missing:
        typer.echo(f"{len(res.missing)} rows have no action (nothing was imported):")
        for m in res.missing:
            typer.echo(f"  {m}")
        raise typer.Exit(1)
    typer.echo(f"decisions: {len(res.stored)} new or changed, {len(res.unchanged)} unchanged, "
               f"{len(res.confirmed)} confirmed as proposed")
    cfg, store, pairs, _ = _resolve_all_photos(folder, True)  # offline: identify cached every answer
    books = [b for b, _ in pairs]
    bt.save_books(store, batch, books)
    _write_books_report(pairs, batch_paths(cfg, batch).identify)
    pending = [b for b in books if b.status == "pending_review"]
    if pending:
        typer.echo(f"{len(pending)} books are still pending review:")
        for b in pending:
            typer.echo(f"  {b.id} {b.author} · {b.title} [{', '.join(b.photo_names)}]")
        raise typer.Exit(1)
    counts = Counter(b.status for b in books)
    priced = [b for b in books if b.status in PRICED_STATUSES]
    typer.echo(f"{len(books)} books: {len(priced)} go to price search "
               f"({', '.join(f'{s} {counts[s]}' for s in PRICED_STATUSES if counts[s])}), "
               f"{counts['exception']} exceptions, {counts['rejected']} rejected")
    for b in books:
        if b.status in ("exception", "rejected"):
            typer.echo(f"  {b.status:9} {b.author} · {b.title} [{', '.join(b.photo_names)}]")
    fp = bt.identify_fingerprint(books)
    if bt.gate_state(store, batch, "identify", fp) == "done":
        typer.echo(f"gate 2.1 already confirmed at {bt.gate(store, batch, 'identify')['confirmed_at'][:16]}")
    elif not _ask(f"Confirm these {len(priced)} books for price search?"):
        typer.echo("not confirmed: nothing recorded")
        raise typer.Exit(1)
    else:
        bt.record_gate(store, batch, "identify", fp, {"books": len(books), "priced": len(priced),
                                                      **{k: v for k, v in counts.items()}})
    photos = [p.model_copy(update={"name": f.name}) for f, p in
              zip(_photo_paths(folder), run_ingest(_photo_paths(folder), cfg, store))]
    reg = bt.assign_ids(store, batch, photos, books)
    typer.echo(f"IDs: {len(reg['photos'])} photos (P…), {len(reg['books'])} books (B…)")
    _write_readme(cfg, store, batch)
    typer.echo(f"next: uv run wtb capture {batch}")


# --- gate 2.2 ---------------------------------------------------------------------------------------

@app.command("capture")
def capture(batch: str,
            sites: str = typer.Option("", help="comma-separated site modules; default: config [offers].sites"),
            redo: bool = typer.Option(False, help="ignore cached ok/none attempts"),
            sequential: bool = typer.Option(False, help="one browser, one site at a time")):
    """Stages 5-6 for the batch's confirmed books (needs gate 2.1): screenshots into batches/BATCH/2-capture/,
    then the proof sheet batches/BATCH/2-capture/proof.xlsx. Live, resumable: cached attempts are not repeated."""
    from .stages.offers import PRICED_STATUSES
    cfg, store = _ctx()
    books = _books(store, batch)
    try:
        bt.require(store, batch, "identify", bt.identify_fingerprint(books), f"wtb confirm identify {batch}")
    except bt.GateError as e:
        _fail(e)
    _activate(store, books)
    priced = [b for b in books if b.status in PRICED_STATUSES]
    s = _run_offers(cfg, store, priced, _sites(cfg, sites), redo, sequential, batch_paths(cfg, batch))
    if s["blocked_or_error"]:
        typer.echo(f"{len(s['blocked_or_error'])} site attempts blocked or failed: run `wtb capture {batch}` "
                   "again to retry them")
    n_look = _proof_build(cfg, store, priced, proof_path(cfg, batch))
    _write_readme(cfg, store, batch)
    typer.echo(f"proof sheet: {proof_path(cfg, batch)} ({n_look} rows need a closer look). Fill `Ваш висновок` "
               f"for every row (✓ так, or ✗ and a reason; other text is refused), save, then: uv run wtb confirm capture {batch}")


@confirm_app.command("capture")
def confirm_capture(batch: str, path: Path | None = typer.Option(None, help="the proof sheet"),
                    allow_pending: bool = typer.Option(False, help="confirm although some sites are still "
                                                                   "blocked or failed")):
    """Gate 2.2: import the proof verdicts (every price needs one), show the counts, ask, record."""
    from .models import PriceVerdict
    from .stages.offers import VERDICT_PREFIX, VERDICT_VERSION
    cfg, store = _ctx()
    books = _books(store, batch)
    try:
        bt.require(store, batch, "identify", bt.identify_fingerprint(books), f"wtb confirm identify {batch}")
    except bt.GateError as e:
        _fail(e)
    bp = batch_paths(cfg, batch)
    path = path or bp.proof_sheet
    if not path.exists():
        raise typer.BadParameter(f"{path} not found: run `wtb capture {batch}` first")
    _activate(store, books)
    n_ok, n_bad, n_empty = _import_verdicts(store, path, bp.logs)
    if n_empty:
        typer.echo(f"{n_empty} prices have no verdict yet: fill them in and run this again (nothing recorded)")
        raise typer.Exit(1)
    sites, want = _sites(cfg, ""), _want(cfg)
    s = _offers_report(cfg, store, sites, want, bp)  # a ✗ became a price exception: refresh
    used = bt.used_attempts(store, books, sites, want)
    unverified = []
    for b, a in used:
        v = store.get_any(b.id, VERDICT_PREFIX + a.site, VERDICT_VERSION, PriceVerdict)
        if v is None or not v.accepted or (v.price, v.currency, v.url) != (a.price, a.currency, a.url):
            unverified.append(f"{b.id} {a.site} {a.price} {a.currency}")
    if unverified:
        typer.echo(f"{len(unverified)} prices in use have no accepted verdict on the proof sheet (a rejected "
                   f"price was replaced, or an offer changed): run `wtb capture {batch}` to rebuild the sheet")
        for u in unverified[:20]:
            typer.echo(f"  {u}")
        raise typer.Exit(1)
    if s["blocked_or_error"] and not allow_pending:
        typer.echo(f"{len(s['blocked_or_error'])} site attempts are blocked or failed: run `wtb capture {batch}` "
                   "again, or pass --allow-pending to confirm without them")
        raise typer.Exit(1)
    priced_books = len({b.id for b, _ in used})
    typer.echo(f"{len(used)} prices for {priced_books} books, all accepted on the proof sheet; "
               f"{n_bad} rejected in this import; outcomes {s['outcomes']}")
    fp = bt.capture_fingerprint(store, books, sites, want)
    if bt.gate_state(store, batch, "capture", fp) == "done":
        typer.echo(f"gate 2.2 already confirmed at {bt.gate(store, batch, 'capture')['confirmed_at'][:16]}")
    elif not _ask(f"Confirm these {len(used)} prices for the report?"):
        typer.echo("not confirmed: nothing recorded")
        raise typer.Exit(1)
    else:
        bt.record_gate(store, batch, "capture", fp, {"prices": len(used), "books_priced": priced_books,
                                                     "outcomes": s["outcomes"]})
    _write_readme(cfg, store, batch)
    typer.echo(f"next: uv run wtb report {batch}")


# --- report (M8) -----------------------------------------------------------------------------------

def _report_inputs(cfg, store, batch: str):
    books = _books(store, batch)
    sites, want = _sites(cfg, ""), _want(cfg)
    try:
        bt.require(store, batch, "identify", bt.identify_fingerprint(books), f"wtb confirm identify {batch}")
        bt.require(store, batch, "capture", bt.capture_fingerprint(store, books, sites, want),
                   f"wtb confirm capture {batch}")
    except bt.GateError as e:
        _fail(e)
    return books, sites, want


def _print_check(problems: list[str], seen: dict) -> None:
    typer.echo(f"check: {seen['files']} files (sha256), {seen['html_links']} index.html links, "
               f"{seen['xlsx_links']} table.xlsx links, {seen['price_cells']} price cells: {len(problems)} problems")
    for p in problems[:40]:
        typer.echo(f"  {p}")


@app.command("report")
def report(batch: str, day: str = typer.Option("", help="YYYY-MM-DD in the folder name (default: today)")):
    """The self-contained report folder batches/BATCH/3-report/BATCH_DATE/ (index.html, table.xlsx, photos/P###,
    screenshots/B###_*) and its .zip, from the cache only (needs gate 2.2). Then checks the folder."""
    from importlib.metadata import version
    from .stages import report as rp
    cfg, store = _ctx()
    books, sites, want = _report_inputs(cfg, store, batch)
    try:
        folder = rp.build(store, batch_paths(cfg, batch).report, batch, books, sites, want, version("whatthebook"), day or None)
    except ValueError as e:
        _fail(e)
    man = json.loads((folder / "manifest.json").read_text())
    c = man["counts"]
    typer.echo(f"{folder}: {c['books']} books ({', '.join(f'{k} {v}' for k, v in c['sheets'].items())}), "
               f"{c['photos']} photos, {c['screenshots']} screenshots")
    zpath = folder.with_name(folder.name + ".zip")
    typer.echo(f"zip: {zpath} ({zpath.stat().st_size / 1e6:.1f} MB)")
    problems, seen = rp.check_report(folder, store, sites, want)
    problems += rp.check_zip(zpath)
    _print_check(problems, seen)
    _write_readme(cfg, store, batch)
    if problems:
        raise typer.Exit(1)
    typer.echo(f"open {folder / 'index.html'}, then: uv run wtb confirm report {batch}")


@app.command("report-check")
def report_check(folder: Path,
                 against: Path | None = typer.Option(None, help="a Drive-mode catalogue to compare table.xlsx "
                                                                 "with (link targets and column K ignored)"),
                 cache: bool = typer.Option(True, help="also compare screenshots and counts with work/state.db")):
    """Check a report folder at any path (an unzipped copy too): every link relative, inside, existing;
    every file's sha256; with the cache, every screenshot equals its attempt's."""
    from .stages import report as rp
    cfg, store = _ctx()
    problems, seen = rp.check_report(folder, store if cache else None, _sites(cfg, ""), _want(cfg))
    _print_check(problems, seen)
    if against is not None:
        diff = rp.diff_workbooks(folder / "table.xlsx", against)
        typer.echo(f"table.xlsx vs {against}: {len(diff)} differences outside meta, link targets and column K")
        for d in diff[:40]:
            typer.echo(f"  {d}")
        problems += diff
    if problems:
        raise typer.Exit(1)


@confirm_app.command("report")
def confirm_report(batch: str):
    """Gate 'report': the newest report folder of the batch must be built from the current confirmed content
    and pass the check; shows the counts, asks, records."""
    from .stages import report as rp
    cfg, store = _ctx()
    books, sites, want = _report_inputs(cfg, store, batch)
    folder = rp.latest_report(batch_paths(cfg, batch).report, batch)
    if folder is None:
        _fail(ValueError(f"no report folder for {batch!r} in {batch_paths(cfg, batch).report}: run `wtb report {batch}`"))
    man = json.loads((folder / "manifest.json").read_text())
    fp = rp.source_fingerprint(store, batch, books, sites, want)
    if man["source_fingerprint"] != fp:
        _fail(ValueError(f"{folder.name} was built before the last change: run `wtb report {batch}` again"))
    problems, seen = rp.check_report(folder, store, sites, want)
    zpath = folder.with_name(folder.name + ".zip")
    problems += rp.check_zip(zpath) if zpath.is_file() else [f"{zpath.name} missing"]
    _print_check(problems, seen)
    if problems:
        raise typer.Exit(1)
    c = man["counts"]
    typer.echo(f"{folder.name}: {c['books']} books, {c['photos']} photos, {c['screenshots']} prices")
    if bt.gate_state(store, batch, "report", fp) == "done":
        typer.echo(f"gate report already confirmed at {bt.gate(store, batch, 'report')['confirmed_at'][:16]}")
    elif not _ask(f"Confirm {folder.name} as the batch's report?"):
        typer.echo("not confirmed: nothing recorded")
        raise typer.Exit(1)
    else:
        bt.record_gate(store, batch, "report", fp, {**c, "folder": folder.name,
                                                    "zip_sha256": rp.sha256(zpath)})
    _write_readme(cfg, store, batch)
    typer.echo(f"report: {folder} and {zpath.name}")


# --- publish (M9) ----------------------------------------------------------------------------------

@app.command("publish")
def publish(batch: str,
            check: int = typer.Option(5, help="open N random price links with no Google session afterwards")):
    """Online publish of the confirmed report (needs gate 'report'): a Drive folder named after the batch in
    the root of the shared folder, with screenshots/B###_* (shared by link) and table-online.xlsx (its price
    links open those screenshots). Asks before it uploads or shares anything, every run."""
    import random
    import zipfile
    from .stages import publish as pb
    from .stages import report as rp
    from .stages import upload as up
    cfg, store = _ctx()
    # everything is also appended to batches/<batch>/logs/publish.log, upload progress included
    log = _run_logger("publish", batch_paths(cfg, batch).logs)

    def fail(e: Exception):
        log(f"STOP: {e}")
        raise typer.Exit(1)

    def ask(question: str) -> bool:
        log(f"asked: {question}")
        yes = _ask(question)
        log(f"answer: {'yes' if yes else 'no'}")
        return yes

    books, sites, want = _report_inputs(cfg, store, batch)
    folder = rp.latest_report(batch_paths(cfg, batch).report, batch)
    if folder is None:
        fail(ValueError(f"no report folder for {batch!r} in {batch_paths(cfg, batch).report}: run `wtb report {batch}`"))
    fp = rp.source_fingerprint(store, batch, books, sites, want)
    try:
        bt.require(store, batch, "report", fp, f"wtb confirm report {batch}")
    except bt.GateError as e:
        fail(e)
    man = pb.manifest(folder)
    if man["source_fingerprint"] != fp:
        fail(ValueError(f"{folder.name} was built before the last change: run `wtb report {batch}` again"))
    problems, seen = rp.check_report(folder, store, sites, want)
    if problems:
        _print_check(problems, seen)
        log(f"report check: {len(problems)} problems")
        raise typer.Exit(1)
    log(f"report {folder.name}: check passed ({seen['files']} files, {seen['price_cells']} prices)")

    drive = up.Rclone(cfg.section("upload").get("remote", "wtb"))
    try:
        base = pb.folder_name(batch, cfg.section("publish").get("folder", "{report}"), folder.name)
        folder_id = pb.find_folder(drive, base)
        remote = pb.listing(drive, base) if folder_id else {}
        mode = cfg.section("publish").get("share", "folder")
        if mode not in pb.SHARE_MODES:
            raise ValueError(f"config [publish] share = {mode!r}: expected one of {pb.SHARE_MODES}")
        state = pb.drive_state(store, batch)
        placed, todo, renamed = pb.plan_screens(man, remote, state.get("files", {}))
    except (up.RcloneError, ValueError) as e:
        fail(e)
    folder_shared = bool(folder_id and state.get("folder_id") == folder_id and state.get("folder_shared"))
    if folder_shared:
        for r in placed.values():
            r.shared = True
    n_shots = len(pb.screenshot_entries(man))
    n_exc = len(pb.uploaded_entries(man)) - n_shots
    unshared = sum(not r.shared for r in placed.values())
    need_share = (not folder_shared) if mode == "folder" else bool(todo or renamed or unshared)
    log(f"Drive folder {drive.path(base)}: {'exists' if folder_id else 'not created yet'}"
               f"{', shared by link' if folder_shared else ''}; screenshots {n_shots} + exception photos {n_exc}: "
               f"{len(placed)} already there, {len(todo) + len(renamed)} to upload; sharing: {mode}")

    # 1. the batch folder and its screenshots (asks every run that changes something on Drive)
    if todo or renamed or need_share:
        what = [f"create the folder {base!r} in the root of the shared folder"] if not folder_id else []
        if todo or renamed:
            what.append(f"upload {len(todo) + len(renamed)} files (screenshots into {base}/{pb.SHOTS_DIR}/, photos "
                        f"of the books with no screenshot into {base}/{pb.EXC_DIR}/)")
        if need_share and mode == "folder":
            what.append(f"share the folder {base!r} 'anyone with the link can view' (everything in it inherits "
                        f"that, {pb.ONLINE_NAME} included; the shared root folder is not changed)")
        elif need_share:
            what.append(f"give {len(todo) + len(renamed) + unshared} files 'anyone with the link can view' "
                        f"(the folders' own sharing is not changed)")
        if not ask("Publish to Drive: " + "; ".join(what) + "?"):
            log("nothing uploaded or shared; nothing recorded")
            raise typer.Exit(1)
        try:
            folder_id = folder_id or pb.ensure_folder(drive, base)
            new, problems = pb.upload_screens(drive, base, folder, man, todo, renamed, log)
            placed.update(new)
            if folder_shared:
                for r in new.values():
                    r.shared = True
            pb.save_drive_state(store, batch, base, folder_id, placed, folder_shared)
            if need_share and mode == "folder" and not problems:
                problems += pb.share_folder(drive, base, placed)
                folder_shared = not problems
                if folder_shared:
                    log(f"shared the folder {base!r}: anyone with the link can view")
            elif need_share:
                problems += pb.share(drive, base, placed, on_shared=lambda r: pb.save_drive_state(
                    store, batch, base, folder_id, placed, folder_shared))
        except up.RcloneError as e:
            fail(e)
        for p in problems:
            log(f"  PROBLEM {p}")
        if problems:
            raise typer.Exit(1)
    pb.save_drive_state(store, batch, base, folder_id, placed, folder_shared)
    missing = [f["file"] for f in pb.uploaded_entries(man) if f["file"] not in placed]
    if missing:
        fail(ValueError(f"{len(missing)} files are not on Drive, e.g. {missing[0]}: nothing published"))
    log(f"in {base}/: {n_shots} screenshots ({pb.SHOTS_DIR}/) + {n_exc} exception photos ({pb.EXC_DIR}/), all shared "
        f"by link"
               + (" (through the folder)" if folder_shared else ""))

    # 2. table-online.xlsx in the report folder, checked against the placed files and the Drive listing
    online = folder / pb.ONLINE_NAME
    urls = {rel: r.url for rel, r in placed.items()}
    written = False
    if not (online.is_file() and (man.get("online") or {}).get("sha256") == rp.sha256(online)):
        pb.write_online(folder, urls, pb.online_note(base))
        man, written = pb.record_local(folder, man), True
    problems, n_links = pb.check_online(folder, man, placed)
    if problems and not written:  # an older table-online.xlsx (other links): write it again
        pb.write_online(folder, urls, pb.online_note(base))
        man, written = pb.record_local(folder, man), True
        problems, n_links = pb.check_online(folder, man, placed)
    problems += pb.check_listing(drive, base, placed)
    problems += rp.check_report(folder, store, sites, want)[0]
    log(f"{online.name}: {n_links} price links, each = the shared file of its screenshot in {base!r} "
               f"(sha256 checked in the Drive listing); differs from table.xlsx only in link targets: "
               f"{len(problems)} problems")
    for p in problems[:40]:
        log(f"  {p}")
    if problems:
        raise typer.Exit(1)
    zpath = folder.with_name(folder.name + ".zip")
    with zipfile.ZipFile(zpath) as z:
        in_zip = f"{folder.name}/{pb.ONLINE_NAME}" in z.namelist()
    if written or not in_zip:
        rp.write_zip(folder, zpath)
        log(f"zip rebuilt with {pb.ONLINE_NAME}: {zpath.name} ({zpath.stat().st_size / 1e6:.1f} MB)")
    zp = rp.check_zip(zpath)
    if zp:
        fail(ValueError("; ".join(zp)))

    # 3. the workbook into the batch folder: asks every time it uploads
    h = rp.sha256(online)
    try:
        name, existing = pb.remote_workbook(drive, base, online)
    except up.RcloneError as e:
        fail(e)
    if existing is not None:
        book = pb.Remote(name, existing["ID"], h)
        log(f"{base}/{name}: these exact bytes are already on Drive ({existing['ID']}): not uploaded again")
    elif not ask(f"Upload {online.name} ({online.stat().st_size / 1e3:.0f} KB, sha256 {h[:12]}) to the Drive "
                  f"folder {base!r} as {name!r}? Its sharing is not changed."):
        log(f"not uploaded: {online} is ready locally; nothing recorded")
        raise typer.Exit(1)
    else:
        try:
            book = pb.upload_workbook(drive, base, online, name)
        except up.RcloneError as e:
            fail(e)
        log(f"uploaded {base}/{name} ({book.id}); sha256 read back from Drive = local {h[:12]}")

    # 4. links opened with no Google session, as a reader of the workbook would
    fails = 0
    if folder_shared:
        perms = up.is_anyone_reader(drive.dir_permissions(base))
        fails += perms is False
        log(f"  folder {base}: anyone-with-link permission: {perms}")
    for r in random.sample(sorted(placed.values(), key=lambda r: r.path), min(check, len(placed))):
        ok, why = up.check_public(r.url)
        perms = None if folder_shared else up.is_anyone_reader(drive.permissions(base, r.path))
        fails += not ok or perms is False
        log(f"  check {r.path}: {'opens' if ok else 'FAILS'} without sign-in ({why})"
                   + (" (inherited from the folder)" if folder_shared else f"; anyone-with-link permission: {perms}"))
    if fails:
        fail(ValueError(f"{fails} links do not open without a Google session: not recorded as published"))
    pb.record(store, batch, {"layout": "batch-folder", "report": folder.name, "table_sha256": h,
                             "zip_sha256": rp.sha256(zpath), "drive_folder": base, "drive_folder_id": folder_id,
                             "drive_name": book.path, "drive_id": book.id, "price_links": n_links,
                             "screenshots": n_shots, "exception_photos": n_exc, "opened": min(check, len(placed)),
                             "sharing": "folder" if folder_shared else "files"})
    _write_readme(cfg, store, batch)
    log(f"published: https://drive.google.com/drive/folders/{folder_id} ({base}/{name}: {book.url}); "
               f"local copy {online}")


def _publish_state(store, cfg, batch: str) -> str:
    from .stages import publish as pb
    from .stages import report as rp
    rec = pb.last(store, batch)
    if rec is None:
        return "pending"
    folder = rp.latest_report(batch_paths(cfg, batch).report, batch)
    online = folder / pb.ONLINE_NAME if folder else None
    if folder is None or rec["report"] != folder.name or not online.is_file() or rp.sha256(online) != rec["table_sha256"]:
        return "stale"
    return "done"


# --- status -----------------------------------------------------------------------------------------

def _status(cfg, store, batch: str) -> tuple[list[str], str]:
    """(one line per gate and publish, the next command) of a registered batch."""
    from .stages.publish import last as last_publish
    from .stages.report import source_fingerprint
    books = bt.load_books(store, batch) or []
    sites, want = _sites(cfg, ""), _want(cfg)
    states = {"identify": bt.gate_state(store, batch, "identify", bt.identify_fingerprint(books)),
              "capture": bt.gate_state(store, batch, "capture", bt.capture_fingerprint(store, books, sites, want))}
    states["report"] = bt.gate_state(store, batch, "report", source_fingerprint(store, batch, books, sites, want))
    lines = []
    for g, st in states.items():
        at = (bt.gate(store, batch, g) or {}).get("confirmed_at", "")[:16]
        lines.append(f"gate {g:9} {st:8} {at}")
    pub = _publish_state(store, cfg, batch)
    lines.append(f"publish      {pub:8} {(last_publish(store, batch) or {}).get('published_at', '')[:16]}")
    nxt = (f"wtb identify {batch}" if not books else
           f"wtb confirm identify {batch}" if states["identify"] != "done" else
           f"wtb capture {batch}, then wtb confirm capture {batch}" if states["capture"] != "done" else
           f"wtb report {batch}, then wtb confirm report {batch}" if states["report"] != "done" else
           f"wtb publish {batch}" if pub != "done" else
           "nothing: the report is confirmed and published")
    return lines, nxt


def _write_readme(cfg, store, batch: str) -> Path:
    """batches/BATCH/README.md: the folder map and where the batch stands."""
    bp = batch_paths(cfg, batch)
    lines, nxt = _status(cfg, store, batch) if bt.registry(store, batch) else ([], f"wtb identify {batch}")
    bp.root.mkdir(parents=True, exist_ok=True)
    write_text(bp.readme, batch_readme(bp, [*lines, f"next: {nxt}"]))
    return bp.readme


@app.command("status")
def status(batch: str):
    """Gates of the batch (done / stale / pending), the next command, and where its files are. Also rewrites
    batches/BATCH/README.md."""
    cfg, store = _ctx()
    reg = bt.registry(store, batch)
    if reg is None:
        typer.echo(f"batch {batch!r} is not registered: put photos in {batch_paths(cfg, batch).photos}/ and run "
                   f"`wtb identify {batch}`")
        raise typer.Exit(1)
    books = bt.load_books(store, batch) or []
    lines, nxt = _status(cfg, store, batch)
    typer.echo(f"batch {batch}: {batch_paths(cfg, batch).root}, {len(books)} books, "
               f"{len(reg.get('photos', {}))} photos with IDs")
    for line in lines:
        typer.echo(f"  {line}")
    typer.echo(f"next: {nxt}")
    _write_readme(cfg, store, batch)
