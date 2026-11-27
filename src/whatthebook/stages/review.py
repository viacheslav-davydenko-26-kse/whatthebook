"""Stage 4: the human review queue.

`export_review` writes work/review.xlsx (one row per book needing review, with a thumbnail, the
Lens evidence, the top catalogue candidates and the reasons). The owner fills in `action`
(accept / override / reject) and any override fields; `import_review` reads the decisions back
and `apply_decisions` turns them into `accepted` / `rejected` books. Nothing in `pending_review`
reaches the offers stage. See docs/stages/identification.md."""

from __future__ import annotations

import hashlib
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


def export_review(items: list[tuple[Book, list[PhotoEvidence]]], path: Path) -> int:
    """Write the review workbook for the given (book, evidence group) pairs. Returns the row count."""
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
                  "candidates": _candidates_text(g)}
        for col, h in enumerate(header, 1):
            cell = ws.cell(row=r, column=col, value=values.get(h))
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if h in EDIT_COLS:
                cell.fill = edit_fill
        dv.add(f"{ws.cell(row=r, column=header.index('action') + 1).coordinate}")
        for e in g[:2]:
            t = _thumb(e.photo.norm_path, thumbs)
            if t:
                img = XLImage(str(t))
                ws.add_image(img, ws.cell(row=r, column=header.index("thumbnail") + 1).coordinate)
                break  # one thumbnail per row keeps the sheet readable; photo names list the rest
        ws.row_dimensions[r].height = THUMB_PX * 0.75 + 4
    ws.freeze_panes = "B2"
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


def import_review(path: Path, store: Store) -> list[ReviewDecision]:
    """Read decisions from the review workbook and cache them (stage 'review'). Rows without an
    action are left pending. Raises ValueError on an unknown action or an override without fields."""
    ws = load_workbook(path)[SHEET]
    header = [c.value for c in ws[1]]
    out: list[ReviewDecision] = []
    now = datetime.now(timezone.utc)
    for row in ws.iter_rows(min_row=2, values_only=True):
        rec = dict(zip(header, row))
        action = (rec.get("action") or "").strip().lower()
        if not action:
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
        d = ReviewDecision(book_id=book_id, action=action, overrides=overrides, photos=photos,
                           note=str(rec.get("note") or "").strip(), decided_at=now)
        store.put(d.book_id, STAGE, VERSION, d)
        out.append(d)
    return out


def apply_decisions(books: list[Book], store: Store) -> list[Book]:
    """Return books with cached review decisions applied (accepted / rejected + overrides), plus
    books the reviewer added."""
    out, added = [], []
    by_name = {n: i for b in books for n, i in zip(b.photo_names, b.photo_ids)}
    rows = store.db.execute("SELECT data FROM results WHERE stage=? AND version=? AND status='ok' "
                            "AND item_id LIKE 'manual-%' ORDER BY item_id", (STAGE, VERSION)).fetchall()
    for (data,) in rows:
        d = ReviewDecision.model_validate_json(data)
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
