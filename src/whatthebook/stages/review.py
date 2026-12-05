"""Stage 4: the human review queue.

`export_review` writes work/review.xlsx (one row per book needing review, with a thumbnail, the
Lens evidence, the top catalogue candidates and the reasons). The owner fills in `action`
(accept / override / reject) and any override fields; `import_review` reads the decisions back
and `apply_decisions` turns them into `accepted` / `rejected` books. Nothing in `pending_review`
reaches the offers stage. See docs/stages/identification.md."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from PIL import Image

from ..fsutil import atomic_path
from ..models import Book, ReviewDecision
from ..store import Store
from .resolve import PhotoEvidence, score_candidate

STAGE, VERSION = "review", 1
SHEET = "review"

INFO_COLS = ["book_id", "status", "confidence", "photos", "thumbnail", "proposed", "reasons",
             "lens_overview", "candidates"]
# Editable: blank override = keep the proposed value.
EDIT_COLS = ["action", "author", "title", "language", "publisher", "year", "year_certain",
             "volumes", "quantity", "isbn", "note"]
OVERRIDE_FIELDS = ["author", "title", "language", "publisher", "year", "year_certain", "volumes",
                   "quantity", "isbn"]
THUMB_PX = 220


def _proposed(b: Book) -> str:
    year = f"{b.year}{'' if b.year_certain else '?'}" if b.year else "?"
    vol = f" ({b.volumes})" if b.volumes else ""
    return (f"{b.author or '?'} · {b.title or '?'}{vol}\nlang={b.language or '?'} · "
            f"{b.publisher or '?'} · {year}" + (f" · ISBN {b.isbn}" if b.isbn else ""))


def _candidates_text(g: list[PhotoEvidence], n: int = 3) -> str:
    seen, rows = set(), []
    for e in g:
        for c in e.ident.candidates:
            rows.append((score_candidate(c, e.ident.claim), c))
    out = []
    for s, c in sorted(rows, key=lambda r: -r[0]):
        key = (c.title.lower(), c.publisher.lower(), c.year)
        if key in seen:
            continue
        seen.add(key)
        out.append(f"{s:.2f} [{c.source}] {', '.join(c.authors[:2]) or '?'} · {c.title}"
                   f"{(': ' + c.subtitle) if c.subtitle else ''} · {c.publisher or '?'} · {c.year or '?'}"
                   f" · {c.language or '?'}" + (f" · ISBN {c.isbns[0]}" if c.isbns else ""))
        if len(out) >= n:
            break
    return "\n".join(out) or "(no catalogue candidates)"


def _thumb(norm_path: str, out_dir: Path) -> Path | None:
    src = Path(norm_path)
    if not src.exists():
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / (src.stem + ".png")
    if not dst.exists():
        with Image.open(src) as im:
            im.thumbnail((THUMB_PX, THUMB_PX))
            im.save(dst)
    return dst


def _photo_link(b: Book, g: list[PhotoEvidence]) -> str | None:
    """file:// link to the book's first original photo that exists on disk. A cell holds one link, so a
    book with several photos links its first one; the cell text still lists every name."""
    paths = {e.photo.name: e.photo.path for e in g}
    for name in b.photo_names:
        p = Path(paths.get(name, ""))
        if paths.get(name) and p.is_file():
            return p.resolve().as_uri()
    return None


def export_review(items: list[tuple[Book, list[PhotoEvidence]]], path: Path,
                  prefill: dict[str, dict] | None = None, help_lines: list[str] | None = None) -> int:
    """Write the review workbook for the given (book, evidence group) pairs. Returns the row count.
    `prefill` maps a book id to values for the editable columns (the gate sheet pre-fills `accept` and
    the owner's earlier decisions); `help_lines` adds a sheet that says how to fill it in."""
    prefill = prefill or {}
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    header = INFO_COLS + EDIT_COLS
    ws.append(header)
    edit_fill = PatternFill("solid", fgColor="FFF2CC")
    for i, h in enumerate(header, 1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True)
        if h in EDIT_COLS:
            cell.fill = edit_fill
    dv = DataValidation(type="list", formula1='"accept,override,reject,add,exception"', allow_blank=True)
    ws.add_data_validation(dv)
    thumbs = path.parent / "review_thumbs"
    widths = {"book_id": 14, "status": 14, "confidence": 10, "photos": 22, "thumbnail": 32,
              "proposed": 45, "reasons": 50, "lens_overview": 60, "candidates": 70, "action": 10,
              "note": 30}
    for col, h in enumerate(header, 1):
        ws.column_dimensions[ws.cell(row=1, column=col).column_letter].width = widths.get(h, 16)
    for r, (b, g) in enumerate(items, 2):
        overview = "\n---\n".join(e.lens.ai_overview[:700] for e in g if e.lens.ai_overview) or \
            "\n".join(m.title for e in g for m in e.lens.matches[:6]) or "(no Lens evidence)"
        if any(e.lens.status != "ok" for e in g):
            overview = f"(Lens: {', '.join(e.lens.status + ' ' + e.lens.error for e in g)})\n" + overview
        values = {"book_id": b.id, "status": b.status, "confidence": b.confidence,
                  "photos": "\n".join(b.photo_names), "thumbnail": "", "proposed": _proposed(b),
                  "reasons": "\n".join(b.reasons), "lens_overview": overview,
                  "candidates": _candidates_text(g), **prefill.get(b.id, {})}
        for col, h in enumerate(header, 1):
            cell = ws.cell(row=r, column=col, value=values.get(h))
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if h in EDIT_COLS:
                cell.fill = edit_fill
        dv.add(f"{ws.cell(row=r, column=header.index('action') + 1).coordinate}")
        link = _photo_link(b, g)
        if link:
            cell = ws.cell(row=r, column=header.index("photos") + 1)
            cell.hyperlink = link
            cell.font = Font(color="0563C1", underline="single")
        for e in g[:2]:
            t = _thumb(e.photo.norm_path, thumbs)
            if t:
                img = XLImage(str(t))
                ws.add_image(img, ws.cell(row=r, column=header.index("thumbnail") + 1).coordinate)
                break  # one thumbnail per row keeps the sheet readable; photo names list the rest
        ws.row_dimensions[r].height = THUMB_PX * 0.75 + 4
    ws.freeze_panes = "B2"
    if help_lines:
        wh = wb.create_sheet("як заповнити")
        for line in help_lines:
            wh.append([line])
        wh.column_dimensions["A"].width = 120
    path.parent.mkdir(parents=True, exist_ok=True)
    with atomic_path(path) as tmp:
        wb.save(tmp)
    return len(items)


def _coerce(field: str, v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if field in ("year", "quantity"):
        return int(str(v).strip().rstrip("?"))
    if field == "year_certain":
        return str(v).strip().lower() in ("1", "true", "yes", "y", "так")
    return str(v).strip()


def read_review(path: Path) -> list[tuple[dict, ReviewDecision | None]]:
    """Parse every row of the review workbook: (row values, decision or None when `action` is empty).
    Nothing is stored. Raises ValueError on an unknown action or an override without fields."""
    ws = load_workbook(path)[SHEET]
    header = [c.value for c in ws[1]]
    out: list[tuple[dict, ReviewDecision | None]] = []
    now = datetime.now(timezone.utc)
    for row in ws.iter_rows(min_row=2, values_only=True):
        rec = dict(zip(header, row))
        if not any(v not in (None, "") for v in rec.values()):
            continue  # a fully empty row
        action = (rec.get("action") or "").strip().lower()
        if not action:
            out.append((rec, None))
            continue
        if action not in ("accept", "override", "reject", "add", "exception"):
            raise ValueError(f"{rec.get('book_id')}: unknown action {action!r} "
                             "(use accept, override, reject, add or exception)")
        overrides = {f: _coerce(f, rec.get(f)) for f in OVERRIDE_FIELDS}
        overrides = {k: v for k, v in overrides.items() if v is not None}
        photos = [x for x in str(rec.get("photos") or "").replace(",", " ").split() if x]
        if action == "add" or (action == "exception" and not rec.get("book_id")):
            # a new row (e.g. a stray volume in a spine photo): book_id blank, photos + author + title given
            if not (photos and overrides.get("title") and overrides.get("author")):
                raise ValueError(f"action {action!r} on a new row needs photos, author and title")
            book_id = "manual-" + hashlib.sha256(
                "|".join([*sorted(photos), overrides["author"], overrides["title"]]).encode()).hexdigest()[:8]
        elif not rec.get("book_id"):
            raise ValueError(f"action {action!r} on a row without book_id")
        else:
            book_id = rec["book_id"]
        if action == "override" and not overrides:
            raise ValueError(f"{book_id}: action 'override' but no override fields filled in")
        out.append((rec, ReviewDecision(book_id=book_id, action=action, overrides=overrides, photos=photos,
                                        note=str(rec.get("note") or "").strip(), decided_at=now)))
    return out


def import_review(path: Path, store: Store) -> list[ReviewDecision]:
    """Read decisions from the review workbook and cache them (stage 'review'). Rows without an
    action are left pending. Raises ValueError on an unknown action or an override without fields;
    then nothing is stored."""
    out = [d for _, d in read_review(path) if d is not None]
    for d in out:
        store.put(d.book_id, STAGE, VERSION, d)
    return out


def same_decision(a: ReviewDecision, b: ReviewDecision) -> bool:
    return (a.action, a.overrides, sorted(a.photos), a.note) == (b.action, b.overrides, sorted(b.photos), b.note)


def decision_prefill(d: ReviewDecision) -> dict:
    """The editable-column values that read back as exactly this decision."""
    vals = {"action": d.action, "note": d.note}
    for k, v in d.overrides.items():
        vals[k] = ("yes" if v else "no") if k == "year_certain" else v
    return vals


AUTO_STATUSES = ("auto", "auto_flagged")


@dataclass
class GateImport:
    stored: list[ReviewDecision] = field(default_factory=list)     # new or changed decisions, now cached
    unchanged: list[ReviewDecision] = field(default_factory=list)  # equal to the cached decision
    confirmed: list[str] = field(default_factory=list)  # `accept` on an auto row: confirmed, status kept
    missing: list[str] = field(default_factory=list)    # rows without an action, books without a row


def import_gate_sheet(path: Path, store: Store, books: list[Book]) -> GateImport:
    """Gate 2.1: every book must have an action. If any is missing, nothing is stored. An `accept` with
    no field changed on an `auto`/`auto_flagged` book is a confirmation only: no decision is cached, so
    the book keeps its status (and its note "видання не підтверджено" until the proof sheet confirms the
    edition). A row equal to the cached decision is left as it is."""
    rows = read_review(path)
    res = GateImport()
    by_id = {b.id: b for b in books}
    seen = set()
    for rec, d in rows:
        seen.add(d.book_id if d is not None else rec.get("book_id"))
        if d is None:
            res.missing.append(str(rec.get("book_id") or rec.get("photos") or "?").replace("\n", " "))
    res.missing += [f"{b.id} (no row in the sheet)" for b in books if b.id not in seen]
    if res.missing:
        return res
    for _, d in rows:
        old = store.get(d.book_id, STAGE, VERSION, ReviewDecision)
        b = by_id.get(d.book_id)
        if old is not None and same_decision(old, d):
            res.unchanged.append(old)
        elif old is None and d.action == "accept" and not d.overrides and b is not None \
                and b.status in AUTO_STATUSES:
            res.confirmed.append(d.book_id)
        else:
            store.put(d.book_id, STAGE, VERSION, d)
            res.stored.append(d)
    return res


def apply_decisions(books: list[Book], store: Store) -> list[Book]:
    """Return books with cached review decisions applied (accepted / rejected + overrides), plus
    books the reviewer added."""
    out, added = [], []
    by_name = {n: i for b in books for n, i in zip(b.photo_names, b.photo_ids)}
    rows = store.db.execute("SELECT data FROM results WHERE stage=? AND version=? AND status='ok' "
                            "AND item_id LIKE 'manual-%' ORDER BY item_id", (STAGE, VERSION)).fetchall()
    for (data,) in rows:
        d = ReviewDecision.model_validate_json(data)
        if not any(n in by_name for n in d.photos):
            continue  # added from a photo of another batch: it does not belong to these books
        b = Book(id=d.book_id, photo_ids=[by_name.get(n, n) + "#manual" for n in d.photos],
                 photo_names=d.photos, confidence=1.0,
                 status="exception" if d.action == "exception" else "accepted",
                 reasons=[f"review: {d.action} (added)" + (f" ({d.note})" if d.note else "")])
        for k, v in d.overrides.items():
            setattr(b, k, v)
        if "year" in d.overrides and "year_certain" not in d.overrides:
            b.year_certain = True
        added.append(b)
    for b in books:
        d = store.get(b.id, STAGE, VERSION, ReviewDecision)
        if not d:
            out.append(b)
            continue
        b = b.model_copy(deep=True)
        if d.action == "add":
            continue
        if d.action == "reject":
            b.status = "rejected"
        elif d.action == "exception":
            b.status = "exception"  # not priced; listed for research by hand or more photos later
        else:
            for k, v in d.overrides.items():
                setattr(b, k, v)
            if "year" in d.overrides and "year_certain" not in d.overrides:
                b.year_certain = True  # a year typed in by the human, from the book in hand
            b.status = "accepted"
        b.reasons = [*b.reasons, f"review: {d.action}" + (f" ({d.note})" if d.note else "")]
        out.append(b)
    return out + added
