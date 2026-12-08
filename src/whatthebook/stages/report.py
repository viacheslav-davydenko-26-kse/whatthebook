"""The self-contained report folder of a batch (M8): `reports/<batch>_<YYYY-MM-DD>/` plus a `.zip`.

Offline; it reads only the stage cache and copies files. Everything in the folder links with relative paths
only, so the folder (or the extracted zip) works at any path, on any machine, with no network:

    index.html          one card per book: photos, identification, every price with its screenshot
    table.xlsx          the catalogue (the Drive-mode layout of stages/export.py), price links relative,
                        plus column K `фото` (the photo IDs P###)
    photos/P###.jpg     the batch's photos, original bytes, renamed by their gate-2.1 ID
    photos/small/       thumbnails for index.html
    screenshots/        the priced screenshots, flat: `B###_<Title>-<Site>-<price column>.jpg` (B### = the book)
    exception_photos/   the photos of every book with no screenshot (no offers, exceptions, to check), flat:
                        `B###_P###.jpg`; column K of such a row links to the book's first one (owner, 2026-12-08)
    manifest.json       every file with its sha256, and the book/site/price of every screenshot
    README.txt          what is where

`check_report` re-opens a folder (anywhere) and checks every `href`/`src` of index.html and every
hyperlink of table.xlsx: relative, inside the folder, existing; every manifest file's sha256; with the cache,
every screenshot's bytes equal the attempt's. The folder is built next to its final place and renamed in, so
a killed build never leaves a half-written report."""

from __future__ import annotations

import hashlib
import html
import json
import shutil
import zipfile
from datetime import datetime, timezone
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

from ..fsutil import atomic_path
from ..models import Book, Photo, SiteAttempt
from . import batch as bt
from . import export as ex
from . import ingest as ingest_stage
from .index import CSS, JS, SITE_NAMES, book_attempts
from .offers import PRICED_STATUSES, STAGE_PREFIX, VERSION

REPORT_VERSION = 1
ONLINE_NAME = "table-online.xlsx"  # written by `wtb publish` (stages/publish.py), listed under manifest["online"]
EXC_DIR = "exception_photos"  # photos of the books with no screenshot, linked from column K
THUMB_PX = 480
LOCAL_NOTE = ("кожна ціна відкриває скриншот у папці screenshots/ поруч із цим файлом (відносне посилання: "
              "папку можна переносити цілком), де ця ціна обведена")
SHEET_ORDER = {s: k for k, s in enumerate(ex.SHEETS)}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def report_name(batch: str, day: str) -> str:
    return f"{bt.check_name(batch)}_{day}"


def source_fingerprint(store, batch: str, books: list[Book], sites: list[str], want: int) -> str:
    """What a report is built from: both gates' content and the photo IDs. Gate 'report' is stale when it
    changes (a book or price changed after the report was built)."""
    reg = bt.registry(store, batch) or {}
    return bt._digest([bt.identify_fingerprint(books), bt.capture_fingerprint(store, books, sites, want),
                       sorted((k, v["id"]) for k, v in reg.get("photos", {}).items()),
                       sorted(reg.get("books", {}).items())])


def latest_report(reports_dir: Path, batch: str) -> Path | None:
    """The newest report folder of the batch (by build time in its manifest)."""
    best = None
    for d in sorted(reports_dir.glob(f"{batch}_*")):
        m = d / "manifest.json"
        if d.is_dir() and m.is_file():
            data = json.loads(m.read_text())
            if data.get("batch") == batch and (best is None or data["built_at"] > best[0]):
                best = (data["built_at"], d)
    return best[1] if best else None


# --- plan ---------------------------------------------------------------------------------------------

def plan(store, batch: str, books: list[Book], sites: list[str], want: int) -> dict:
    """Which files go where: photos by P### and screenshots by B###, from the batch registry."""
    reg = bt.registry(store, batch)
    if reg is None:
        raise ValueError(f"batch {batch!r} is not registered")
    folder, pmap, bmap = Path(reg["folder"]), reg.get("photos", {}), reg.get("books", {})
    missing = [b.id for b in books if b.id not in bmap]
    if missing:
        raise ValueError(f"{len(missing)} books have no B### ID (run `wtb confirm identify {batch}`): {missing[:5]}")
    photos = []
    for pid, v in sorted(pmap.items(), key=lambda kv: kv[1]["id"]):
        src = folder / v["name"]
        if not src.is_file():
            raise ValueError(f"photo {v['id']} {src} is missing")
        if bt.file_id(src) != pid:
            raise ValueError(f"photo {v['id']} {src} changed since gate 2.1 (bytes differ)")
        ph = store.get(pid, ingest_stage.STAGE, ingest_stage.VERSION, Photo)
        photos.append({"id": v["id"], "photo_id": pid, "source": v["name"], "src": src,
                       "norm": Path(ph.norm_path) if ph and ph.norm_path else None,
                       "file": f"photos/{v['id']}{src.suffix.lower()}", "thumb": f"photos/small/{v['id']}.jpg"})
    by_pid = {p["photo_id"]: p for p in photos}
    shots, codes, exc = [], {}, []
    for b in books:
        code = bmap[b.id]
        own = [by_pid[pid] for pid in dict.fromkeys(p.split("#")[0] for p in b.photo_ids) if pid in by_pid]
        codes[b.id] = ", ".join(p["id"] for p in own)
        used = [a for _, a, role in book_attempts(store, b, sites, want) if role == "used"] \
            if b.status in PRICED_STATUSES else []
        if not used:  # no screenshot: the photos go to exception_photos/ so the row can be checked by hand
            exc += [{"book_id": b.id, "book": code, "photo": p["id"], "photo_id": p["photo_id"], "src": p["src"],
                     "file": f"{EXC_DIR}/{code}_{p['id']}{p['src'].suffix.lower()}"} for p in own]
        for col, a in enumerate(used, 1):
            src = Path(a.screenshot)
            if not src.is_file():
                raise ValueError(f"{code} {a.site}: screenshot {src} is missing")
            shots.append({"book_id": b.id, "book": code, "site": a.site, "col": col, "price": a.price,
                          "currency": a.currency, "visible_price": a.visible_price, "url": a.url,
                          "src": src, "file": f"screenshots/{code}_{src.name}"})
    return {"reg": reg, "photos": photos, "shots": shots, "exc_photos": exc, "book_codes": dict(bmap),
            "photo_codes": codes}


def photo_links(entries) -> dict[str, str]:
    """book id -> its first exception photo (column K's link), from plan entries or manifest files."""
    out: dict[str, str] = {}
    for e in entries:
        if e.get("kind", "exception_photo") == "exception_photo":
            out.setdefault(e["book_id"], e["file"])
    return out


# --- build --------------------------------------------------------------------------------------------

def _copy(src: Path, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return sha256(dst)


def _thumb(src: Path, dst: Path) -> str:
    from PIL import Image, ImageOps
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((THUMB_PX, THUMB_PX))
        im.save(dst, "JPEG", quality=82)
    return sha256(dst)


def build(store, reports_dir: Path, batch: str, books: list[Book], sites: list[str], want: int,
          version: str = "", day: str | None = None) -> Path:
    """Build `reports_dir/<batch>_<day>/` and its zip. An existing folder of the same name is replaced only
    after the new one is complete."""
    day = day or datetime.now().strftime("%Y-%m-%d")
    name = report_name(batch, day)
    final = reports_dir / name
    part = reports_dir / f".{name}.part"
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    pl = plan(store, batch, books, sites, want)
    files = []
    for p in pl["photos"]:
        files.append({"file": p["file"], "sha256": _copy(p["src"], part / p["file"]), "kind": "photo",
                      "photo": p["id"], "photo_id": p["photo_id"], "source": p["source"]})
        thumb_src = p["norm"] if p["norm"] and p["norm"].is_file() else p["src"]
        files.append({"file": p["thumb"], "sha256": _thumb(thumb_src, part / p["thumb"]), "kind": "thumb",
                      "photo": p["id"]})
    for s in pl["shots"]:
        files.append({"file": s["file"], "sha256": _copy(s["src"], part / s["file"]), "kind": "screenshot",
                      **{k: s[k] for k in ("book_id", "book", "site", "col", "price", "currency", "visible_price",
                                           "url")}})
    for e in pl["exc_photos"]:
        files.append({"file": e["file"], "sha256": _copy(e["src"], part / e["file"]), "kind": "exception_photo",
                      **{k: e[k] for k in ("book_id", "book", "photo", "photo_id")}})
    rel = {(s["book_id"], s["site"]): s["file"] for s in pl["shots"]}
    rows = ex.collect(store, books, sites, want, link_for=lambda a: (rel[(a.book_id, a.site)], False))
    rows.sort(key=lambda r: pl["book_codes"][r.book.id])
    meta = ex.meta_rows(rows, "", version, LOCAL_NOTE)
    meta["фото"] = ("Колонка K: фото книги в папці photos/ (ідентифікатори P###); скриншоти — у папці screenshots/, "
                    "назва файлу починається з B### (номер книги в index.html). Для книг без жодного скриншота "
                    "(нема пропозицій, винятки, перевірка) колонка K відкриває фото книги в папці "
                    f"{EXC_DIR}/ (B###_P###.jpg; усі фото цієї книги мають той самий префікс B###)")
    meta["партія"] = batch
    ex.write(rows, part / "table.xlsx", meta, pl["photo_codes"], photo_links(pl["exc_photos"]))
    (part / "index.html").write_text(render_index(store, batch, books, rows, pl, sites, want, day))
    built_at = datetime.now(timezone.utc).isoformat()
    counts = {"books": len(books), "photos": len(pl["photos"]), "screenshots": len(pl["shots"]),
              "exception_photos": len(pl["exc_photos"]),
              "sheets": {s: sum(r.sheet == s for r in rows) for s in ex.SHEETS[:4]}}
    manifest = {"report_version": REPORT_VERSION, "batch": batch, "name": name, "built_at": built_at,
                "wtb_version": version, "source_fingerprint": source_fingerprint(store, batch, books, sites, want),
                "counts": counts, "files": files}
    (part / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    (part / "README.txt").write_text(readme(batch, name, counts))
    old = reports_dir / f".{name}.old"
    shutil.rmtree(old, ignore_errors=True)
    if final.exists():
        final.rename(old)
    part.rename(final)
    shutil.rmtree(old, ignore_errors=True)
    write_zip(final, reports_dir / f"{name}.zip")
    return final


def write_zip(folder: Path, out: Path) -> Path:
    """Every file under `<name>/` in the archive; JPEGs stored (already compressed), the rest deflated."""
    with atomic_path(out) as tmp:
        with zipfile.ZipFile(tmp, "w") as z:
            for p in sorted(folder.rglob("*")):
                if p.is_file():
                    comp = zipfile.ZIP_STORED if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".xlsx") \
                        else zipfile.ZIP_DEFLATED
                    z.write(p, f"{folder.name}/{p.relative_to(folder).as_posix()}", compress_type=comp)
    return out


def readme(batch: str, name: str, counts: dict) -> str:
    sh = counts["sheets"]
    return f"""WhatTheBook report {name} (batch {batch})

Open index.html in a browser: one card per book with its photos, identification and every price next to the
screenshot that shows it. table.xlsx is the catalogue: every price cell opens its screenshot in screenshots/.
All links are relative, so this folder can be moved, copied or unzipped anywhere; nothing is loaded from the
internet (the shop listing addresses are shown as text).

  index.html          start here
  table.xlsx          Каталог {sh['Каталог']}, нема пропозицій {sh['нема пропозицій']}, перевірка {sh['перевірка']}, \
винятки {sh['винятки']}, meta
  photos/P###.*       the {counts['photos']} photos of the batch (original files, renamed by ID); photos/small/ = thumbnails
  screenshots/        the {counts['screenshots']} priced screenshots: B###_<Title>-<Site>-<price column>.jpg (B### = the book)
  {EXC_DIR}/   the {counts.get('exception_photos', 0)} photos of the books with no screenshot (no offers, exceptions,
                      to check): B###_P###.jpg; column K of their rows in table.xlsx opens the first one
  manifest.json       every file with its sha256; the book, site and price of every screenshot
"""


# --- index.html ---------------------------------------------------------------------------------------

REPORT_CSS = CSS + """
.url{font-size:11px;color:var(--muted);word-break:break-all;user-select:all}.code{font-variant-numeric:tabular-nums}
header nav a{margin-right:12px}
"""
SHEET_LABEL = {"Каталог": "priced", "нема пропозицій": "no offers", "перевірка": "to check", "винятки": "exceptions"}


def _e(s) -> str:
    return html.escape(str(s or ""))


def render_index(store, batch: str, books: list[Book], rows: list, pl: dict, sites: list[str], want: int,
                 day: str) -> str:
    by_photo = {p["photo_id"]: p for p in pl["photos"]}
    shot = {(s["book_id"], s["site"]): s for s in pl["shots"]}
    codes = pl["book_codes"]
    cards, used_photos = [], set()
    for r in rows:
        b = r.book
        code = codes[b.id]
        ph_html = []
        for pid, pname in zip(b.photo_ids, b.photo_names or b.photo_ids):
            p = by_photo.get(pid.split("#")[0])
            if p is None:
                continue
            used_photos.add(p["photo_id"])
            ph_html.append(f'<a href="{_e(p["file"])}"><img loading="lazy" src="{_e(p["thumb"])}" alt="{_e(p["id"])}">'
                           f'</a><div class="small muted">{_e(p["id"])} · {_e(p["source"])}</div>')
        trs = []
        if b.status in PRICED_STATUSES:
            for s, a, role in book_attempts(store, b, sites, want):
                if role == "used":
                    f = shot[(b.id, s)]
                    trs.append(f'<tr><td><b>{_e(SITE_NAMES.get(s, s))}</b><div class="small s-ok">price {f["col"]}'
                               f'</div></td><td class="price">{_e(a.price)} {_e(a.currency)}<div class="small">'
                               f'{_e(a.condition)}</div></td><td><div class="url">{_e(a.url)}</div></td>'
                               f'<td class="shot"><a href="{_e(f["file"])}"><img loading="lazy" src="{_e(f["file"])}" '
                               f'alt=""></a><div class="small muted">{_e(Path(f["file"]).name)}</div></td></tr>')
                elif role in ("none", "exception", "blocked", "error", "not_tried"):
                    label = {"none": "searched: no qualifying used copy", "exception": "price rejected at the check",
                             "blocked": "blocked: not checked", "error": "failed: not checked",
                             "not_tried": "not checked"}[role]
                    cls = "none" if role in ("none", "not_tried") else role
                    trs.append(f'<tr><td><b>{_e(SITE_NAMES.get(s, s))}</b></td><td colspan="3" class="small s-{cls}">'
                               f'{_e(label)}</td></tr>')
        table = ("<table><tr><th>Site</th><th>Price</th><th>Listing</th><th>Screenshot</th></tr>"
                 + "".join(trs) + "</table>") if trs else ""
        meta = " · ".join(x for x in [_e(b.author), _e(b.publisher), _e(b.year or ""), _e(b.language),
                                      _e(b.volumes), f"ISBN {_e(b.isbn)}" if b.isbn else ""] if x)
        chips = [f'<span class="chip">{_e(SHEET_LABEL[r.sheet])} ({_e(r.sheet)})</span>',
                 f'<span class="chip">quantity {b.quantity or 1}</span>',
                 f'<span class="chip">{len(r.prices)} of {want} prices</span>' if r.sheet == "Каталог" else ""]
        notes = f'<div class="small">{_e("; ".join(r.notes))}</div>' if r.notes else ""
        text = f"{code} {b.title} {b.author} {b.isbn} {pl['photo_codes'].get(b.id, '')}".lower()
        cards.append(f'<section class="card" id="{_e(code)}" data-outcome="{_e(r.sheet)}" data-text="{_e(text)}">'
                     f'<div class="photos">{"".join(ph_html)}</div><div><h2><span class="code">{_e(code)}</span>. '
                     f'{_e(ex.title_cell(b))}</h2><div class="meta muted">{meta}</div><div>{"".join(chips)}</div>'
                     f'{notes}{table}</div></section>')
    loose = [p for p in pl["photos"] if p["photo_id"] not in used_photos]
    if loose:
        cards.append('<section class="card" id="unassigned" data-outcome="photos" data-text="photos"><div></div><div>'
                     '<h2>Photos not in any book</h2><div class="photos" style="display:flex;flex-wrap:wrap;gap:6px">'
                     + "".join(f'<div><a href="{_e(p["file"])}"><img loading="lazy" src="{_e(p["thumb"])}" alt=""></a>'
                               f'<div class="small muted">{_e(p["id"])} · {_e(p["source"])}</div></div>' for p in loose)
                     + "</div></div></section>")
    counts = {s: sum(r.sheet == s for r in rows) for s in ex.SHEETS[:4]}
    buttons = [f'<button class="on" data-f="all">all {len(rows)}</button>'] + \
        [f'<button data-f="{_e(s)}">{_e(SHEET_LABEL[s])} {n}</button>' for s, n in counts.items() if n]
    n_prices = len(pl["shots"])
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>WhatTheBook report {_e(batch)}</title>'
            f'<style>{REPORT_CSS}</style></head><body><header><h1>WhatTheBook report: {_e(batch)}</h1>'
            f'<div class="muted">{day} · {len(rows)} books from {len(pl["photos"])} photos · {n_prices} prices, each '
            f'next to the screenshot that shows it (outlined). Used copies only, in the shop\'s currency, without '
            f'shipping.</div><nav class="small"><a href="table.xlsx">table.xlsx</a><a href="README.txt">README.txt</a>'
            f'<a href="manifest.json">manifest.json</a></nav></header><main>'
            f'<div class="bar">{"".join(buttons)}<input id="q" placeholder="filter by B###, P###, title, author, ISBN">'
            f'</div>{"".join(cards)}</main><script>{JS}</script></body></html>')


# --- check --------------------------------------------------------------------------------------------

class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ("href", "src", "srcset", "poster", "data") and v is not None:
                self.links.append((tag, k, v))


def _local_target(folder: Path, base: Path, link: str) -> tuple[Path | None, str]:
    """(resolved file, problem) for a link that must be relative and stay inside `folder`."""
    u = urlparse(link)
    if u.scheme or u.netloc:
        return None, "not relative"
    if not u.path:
        return None, "" if u.fragment else "empty"
    if u.path.startswith("/") or u.path.startswith("\\"):
        return None, "absolute path"
    p = (base / unquote(u.path)).resolve()
    if not p.is_relative_to(folder.resolve()):
        return None, "leaves the folder"
    if not p.is_file():
        return None, "missing"
    return p, ""


def check_report(folder: Path, store=None, sites: list[str] | None = None, want: int = 3) -> tuple[list[str], dict]:
    """Problems with a report folder at any path, and what was checked. With `store` (the cache), every
    screenshot's sha256 is also compared to the attempt's file, and the counts to the batch."""
    folder = Path(folder)
    problems: list[str] = []
    seen = {"html_links": 0, "xlsx_links": 0, "files": 0, "price_cells": 0}
    mpath = folder / "manifest.json"
    if not mpath.is_file():
        return [f"{mpath} missing"], seen
    man = json.loads(mpath.read_text())
    files = {f["file"]: f for f in man["files"]}
    for f in man["files"]:
        p, why = _local_target(folder, folder, f["file"])
        if why:
            problems.append(f"manifest {f['file']}: {why}")
        elif sha256(p) != f["sha256"]:
            problems.append(f"manifest {f['file']}: sha256 differs")
        seen["files"] += 1
    for name in ("index.html", "table.xlsx", "README.txt"):
        if not (folder / name).is_file():
            problems.append(f"{name} missing")
    if (folder / "index.html").is_file():
        lp = _Links()
        lp.feed((folder / "index.html").read_text())
        for tag, attr, link in lp.links:
            for one in ([x.strip().split(" ")[0] for x in link.split(",")] if attr == "srcset" else [link]):
                seen["html_links"] += 1
                _, why = _local_target(folder, folder, one)
                if why:
                    problems.append(f"index.html <{tag} {attr}={one[:80]!r}>: {why}")
    shots = {(f["book_id"], f["col"]): f for f in man["files"] if f["kind"] == "screenshot"}
    seen["photo_links"] = 0
    exc_links = photo_links(man["files"])
    photo_sha = {f["photo_id"]: f["sha256"] for f in man["files"] if f["kind"] == "photo"}
    for f in man["files"]:
        if f["kind"] == "exception_photo" and photo_sha.get(f["photo_id"]) != f["sha256"]:
            problems.append(f"manifest {f['file']}: not the bytes of photo {f['photo']}")
    if (folder / "table.xlsx").is_file():
        from openpyxl import load_workbook
        wb = load_workbook(folder / "table.xlsx")
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    if c.hyperlink is None:
                        continue
                    seen["xlsx_links"] += 1
                    target = c.hyperlink.target or ""
                    _, why = _local_target(folder, folder, target)
                    if why:
                        problems.append(f"table.xlsx {ws.title}!{c.coordinate} {target[:80]!r}: {why}")
            if ws.title not in ex.SHEETS[:4]:
                continue
            for row in ws.iter_rows(min_row=2):
                bid = row[9].value
                kc = row[10] if len(row) > 10 else None
                want_k = exc_links.get(bid)
                got_k = kc.hyperlink.target if kc is not None and kc.hyperlink else ""
                if want_k or got_k:
                    seen["photo_links"] += 1
                    if got_k != (want_k or ""):
                        problems.append(f"table.xlsx {ws.title}!K{row[0].row} ({bid}): photo link {got_k!r} != "
                                        f"{want_k!r}")
                if kc is not None and kc.value and not want_k and all(c.value is None for c in row[4:7]):
                    problems.append(f"table.xlsx {ws.title}!K{row[0].row} ({bid}): no price and no photo in {EXC_DIR}/")
                for k, c in enumerate(row[4:7], 1):
                    if c.value is None:
                        continue
                    seen["price_cells"] += 1
                    f = shots.get((bid, k))
                    target = c.hyperlink.target if c.hyperlink else ""
                    if f is None:
                        problems.append(f"table.xlsx {ws.title}!{c.coordinate} ({bid}): no screenshot in the manifest")
                    elif target != f["file"]:
                        problems.append(f"table.xlsx {ws.title}!{c.coordinate} ({bid}): link {target!r} != {f['file']!r}")
                    elif not isinstance(c.value, (int, float)) or \
                            Decimal(str(c.value)).quantize(Decimal("0.01")) != ex.visible_amount(f["visible_price"]):
                        problems.append(f"table.xlsx {ws.title}!{c.coordinate} ({bid}): {c.value} != visible "
                                        f"{f['visible_price']!r}")
    if seen["price_cells"] != len(shots):
        problems.append(f"{seen['price_cells']} price cells, {len(shots)} screenshots in the manifest")
    counts = man.get("counts", {})
    n_photos = sum(f["kind"] == "photo" for f in man["files"])
    if counts.get("photos") != n_photos or counts.get("screenshots") != len(shots):
        problems.append(f"manifest counts {counts} != files (photos {n_photos}, screenshots {len(shots)})")
    on_disk = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    extra = on_disk - set(files) - {"index.html", "table.xlsx", "README.txt", "manifest.json"}
    online = man.get("online")
    if online:  # table-online.xlsx, written by `wtb publish` (M9)
        p, why = _local_target(folder, folder, online["file"])
        if why:
            problems.append(f"manifest online {online['file']}: {why}")
        elif sha256(p) != online["sha256"]:
            problems.append(f"manifest online {online['file']}: sha256 differs")
        extra.discard(online["file"])
    if extra:
        problems.append(f"{len(extra)} files not in the manifest: {sorted(extra)[:5]}")
    if store is not None:
        problems += _check_against_cache(store, man, shots, sites or [], want)
    return problems, seen


def _check_against_cache(store, man: dict, shots: dict, sites: list[str], want: int) -> list[str]:
    problems = []
    batch = man["batch"]
    reg = bt.registry(store, batch)
    books = bt.load_books(store, batch)
    if reg is None or books is None:
        return [f"batch {batch!r} is not in the cache"]
    n_photos = sum(f["kind"] == "photo" for f in man["files"])
    if n_photos != len(reg.get("photos", {})):
        problems.append(f"{n_photos} photos in the report, {len(reg.get('photos', {}))} in the batch")
    for f in man["files"]:
        if f["kind"] == "photo" and reg["photos"].get(f["photo_id"], {}).get("id") != f["photo"]:
            problems.append(f"{f['file']}: photo {f['photo_id']} is not {f['photo']} in the batch")
    for f in shots.values():
        a = store.get_any(f["book_id"], STAGE_PREFIX + f["site"], VERSION, SiteAttempt)
        if a is None or a.status != "ok":
            problems.append(f"{f['file']}: no ok attempt for {f['book_id']} {f['site']} in the cache")
        elif bt.file_sha256(a.screenshot) != f["sha256"]:
            problems.append(f"{f['file']}: sha256 differs from the attempt's screenshot {a.screenshot}")
        elif (a.price, a.currency) != (f["price"], f["currency"]):
            problems.append(f"{f['file']}: price {f['price']} {f['currency']} != cached {a.price} {a.currency}")
    if sites:
        n_used = len(bt.used_attempts(store, books, sites, want))
        if n_used != len(shots):
            problems.append(f"{len(shots)} screenshots in the report, {n_used} prices in use in the cache")
    return problems


def check_zip(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        names = z.namelist()
    top = {n.split("/")[0] for n in names}
    problems = [f"{path.name}: corrupt member {bad}"] if bad else []
    if len(top) != 1:
        problems.append(f"{path.name}: expected one top folder, got {sorted(top)[:5]}")
    return problems


# --- compare with the Drive-mode catalogue ------------------------------------------------------------

def diff_workbooks(local: Path, drive: Path) -> list[str]:
    """Cell-by-cell differences between table.xlsx and a Drive-mode catalogue, outside `meta`, ignoring link
    targets and column K. Rows are matched by book_id (column J), since the report sorts by B###."""
    from openpyxl import load_workbook
    a, b = load_workbook(local), load_workbook(drive)
    out = []
    for name in ex.SHEETS[:4]:
        if name not in a.sheetnames or name not in b.sheetnames:
            out.append(f"sheet {name!r} missing in one workbook")
            continue

        def rows(ws):
            res = {}
            for row in ws.iter_rows(min_row=2):
                res[row[9].value] = [(c.value, c.number_format, c.hyperlink is not None) for c in row[:10]]
            return res, [c.value for c in ws[1]][:10]
        (ra, ha), (rb, hb) = rows(a[name]), rows(b[name])
        if ha != hb:
            out.append(f"{name}: headers differ")
        for bid in sorted(set(ra) | set(rb), key=str):
            if bid not in ra or bid not in rb:
                out.append(f"{name}: book {bid} only in {'table.xlsx' if bid in ra else drive.name}")
            elif ra[bid] != rb[bid]:
                cols = [ex.HEAD[k] for k in range(10) if ra[bid][k] != rb[bid][k]]
                out.append(f"{name}: book {bid} differs in {cols}")
    return out
