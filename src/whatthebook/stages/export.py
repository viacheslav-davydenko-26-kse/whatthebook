"""Stage 8: the Excel catalogue (`output/catalogue.xlsx`), in the reference workbook's layout.

Offline; it reads only the stage cache. Per price cell: the number is the price as shown in the screenshot
(`SiteAttempt.visible_price`, parsed, and it must equal the recorded price), the number format is the
site's currency, and the hyperlink opens the Drive file holding exactly that screenshot's bytes (by
sha256, stage 7). A screenshot not uploaded yet links to the local file and the `meta` sheet says so.

Sheets: `Каталог` (books with at least one price), `нема пропозицій` (every site searched, nothing
qualified), `перевірка` (pending review, rejected, or a site still blocked), `винятки` (kept out of
pricing), `meta`. Column H `ціна середня` stays empty (owner, 2026-11-27); column I `валюта` names the
currencies of E-G. `check_workbook` re-opens the file and checks all of that."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..fsutil import atomic_path
from ..models import Book, SiteAttempt
from .index import SITE_NAMES, book_attempts
from .offers import PRICED_STATUSES, book_outcome, edition_confirmed
from .proof import CUR_FMT, currencies
from .upload import drive_file

BOOKS_STAGE, BOOKS_VERSION = "books", 1
HEAD = ["Примітка", "Автор, назва", "рік", "кількість", "ціна 1", "ціна 2", "ціна 3", "ціна середня", "валюта",
        "book_id"]
# column widths of the reference workbook (.local/assets/examples), I-J ours
WIDTHS = [12.18, 53.82, 14.0, 8.73, 15.45, 13.73, 13.91, 17.45, 11.0, 14.0]
SHEETS = ["Каталог", "нема пропозицій", "перевірка", "винятки", "meta"]
DRIVE_LINK = re.compile(r"^https://drive\.google\.com/file/d/[A-Za-z0-9_-]{10,}/view$")
LINK_FONT = dict(color="0B57D0", underline="single")
DRIVE_NOTE = "кожна ціна відкриває скриншот на Google Drive (папка «{folder}»), де ця ціна обведена"


def visible_amount(text: str) -> Decimal | None:
    """The number in a captured price text: "US$ 4.54", "$20 . 00" (Amazon's split cents),
    "Acceptable $8.19", "EUR 8.90or Best Offer", "£1,234.56", "12,50 €"."""
    t = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", text or "")
    m = re.search(r"\d[\d,\s]*(?:\.\d+)?", t)
    if not m:
        return None
    tok = m.group(0).strip().replace(" ", "")
    if re.fullmatch(r"\d+,\d{2}", tok):  # decimal comma
        tok = tok.replace(",", ".")
    try:
        return Decimal(tok.replace(",", ""))
    except InvalidOperation:
        return None


def cell_value(a: SiteAttempt) -> float:
    """The price cell's number: the visible price, which must equal the recorded price (never a guess)."""
    v = visible_amount(a.visible_price)
    if v is None or v != Decimal(a.price):
        raise ValueError(f"{a.book_id} {a.site}: visible price {a.visible_price!r} != recorded {a.price}")
    return float(v)


def number_format(currency: str) -> str:
    return CUR_FMT.get(currency, f'#,##0.00 "{currency}"')


def title_cell(b: Book) -> str:
    s = f"{b.author}. {b.title}" if b.author else b.title
    vol = re.sub(r"\s*\(.*?\)\s*", "", b.volumes).strip()  # "4-6 (stray volume)" -> "4-6"
    if re.fullmatch(r"\d+\s*[-–]\s*\d+", vol):
        s += f" (т. {re.sub(r'\s*[-–]\s*', '–', vol)})"
    elif vol and not vol.isdigit() and vol.lower() not in s.lower():
        s += f" ({vol})"
    return s


def _exception_reason(a: SiteAttempt) -> str:
    text = " ".join(n for n in a.notes if n.startswith("exception:")).lower()
    for k, v in [("wrong edition", "інше видання"), ("не те видання", "інше видання"), ("не та книга", "не та книга"),
                 ("не та ціна", "не та ціна")]:
        if k in text:
            return v
    return "відхилено при перевірці"


@dataclass
class Price:
    col: int  # 1..3
    a: SiteAttempt
    value: float
    link: str
    on_drive: bool


@dataclass
class Row:
    book: Book
    sheet: str
    notes: list[str] = field(default_factory=list)
    prices: list[Price] = field(default_factory=list)


def all_books(store) -> list[Book]:
    data = store.get_json("_all", BOOKS_STAGE, BOOKS_VERSION)
    if data is None:
        raise ValueError("no resolved books cached: run `wtb resolve <photos_dir>` first")
    return [Book.model_validate(d) for d in data]


def drive_link(store, a: SiteAttempt) -> tuple[str, bool]:
    """The Drive-mode price link: the Drive file of the screenshot's bytes, or the local file until uploaded."""
    p = Path(a.screenshot)
    d = drive_file(store, p)
    return (d.web_view_link, True) if d else (p.resolve().as_uri(), False)


def collect(store, books: list[Book], sites: list[str], want: int, link_for=None) -> list[Row]:
    """`link_for(attempt) -> (link, on_drive)` picks each price cell's link; default: `drive_link`.
    The report folder (stages/report.py) passes relative paths instead."""
    link_for = link_for or (lambda a: drive_link(store, a))
    rows = []
    for b in books:
        if b.status == "exception":
            rows.append(Row(b, "винятки", [_book_exception_note(b)]))
            continue
        if b.status not in PRICED_STATUSES:
            rows.append(Row(b, "перевірка", [{"pending_review": "чекає перевірки", "rejected": "відхилено"}
                                              .get(b.status, b.status)]))
            continue
        trail = book_attempts(store, b, sites, want)
        atts = [a for _, a, _ in trail if a is not None]
        oc = book_outcome(b, atts, sites, want, edition_confirmed(store, atts, want))
        row = Row(b, "Каталог", list(oc["notes"]))
        for _, a, role in trail:
            if a is not None and role == "exception":
                row.notes.append(f"ціну {SITE_NAMES.get(a.site, a.site)} відхилено: {_exception_reason(a)}")
        for col, a in enumerate([a for _, a, role in trail if role == "used"], 1):
            link, on_drive = link_for(a)
            row.prices.append(Price(col, a, cell_value(a), link, on_drive))
        if not row.prices:
            if oc["pending"]:
                row.sheet = "перевірка"
                row.notes.append("не перевірено: " + ", ".join(SITE_NAMES.get(a.site, a.site) for a in oc["pending"]))
            else:
                row.sheet = "нема пропозицій"
                row.notes.append("вживаних примірників не знайдено")
        elif oc["pending"]:
            row.notes.append("не перевірено: " + ", ".join(SITE_NAMES.get(a.site, a.site) for a in oc["pending"]))
        rows.append(row)
    return rows


def _book_exception_note(b: Book) -> str:
    """A fixed short Ukrainian note for a book kept out of pricing (the owner's own words stay in work/)."""
    text = (" ".join(b.reasons) + " " + b.volumes).lower()
    if "stray volume" in text:
        return "окремий том із комплекту: не оцінювався"
    if "several volumes" in text:
        return "багатотомне видання: перевірити кожен том, не оцінювалось"
    if "journal" in b.title.lower() or "review" in b.title.lower():
        return "випуск журналу: не оцінювався, потрібне дослідження"
    return "виняток: не оцінювалось, перевірити вручну"


PHOTO_HEAD, PHOTO_WIDTH = "фото", 16.0


def write(rows: list[Row], out: Path, meta: dict, photo_codes: dict[str, str] | None = None,
          photo_links: dict[str, str] | None = None) -> None:
    """`photo_codes` (book id -> "P001, P002"), when given, adds column K `фото` (the report folder);
    `photo_links` (book id -> link) makes that cell a link (the photo of a book with no screenshot)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    wb.remove(wb.active)
    sheets = {name: wb.create_sheet(name) for name in SHEETS}
    for name in SHEETS[:4]:
        ws = sheets[name]
        ws.append(HEAD + ([PHOTO_HEAD] if photo_codes is not None else []))
        for c in ws[1]:
            c.font = Font(bold=True)
        for k, w in enumerate(WIDTHS + ([PHOTO_WIDTH] if photo_codes is not None else []), 1):
            ws.column_dimensions[ws.cell(1, k).column_letter].width = w
        ws.freeze_panes = "A2"
    for r in rows:
        ws = sheets[r.sheet]
        b = r.book
        ws.append(["; ".join(r.notes), title_cell(b), b.year or None, b.quantity or 1, None, None, None, None,
                   currencies(p.a for p in r.prices) if r.prices else None, b.id]
                  + ([photo_codes.get(b.id) or None] if photo_codes is not None else []))
        i = ws.max_row
        for p in r.prices:
            c = ws.cell(i, 4 + p.col, p.value)
            c.number_format = number_format(p.a.currency)
            c.hyperlink = p.link
            c.font = Font(**LINK_FONT)
        ws.cell(i, 1).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(i, 10).font = Font(color="8A8A85")
        if photo_codes is not None and (photo_links or {}).get(b.id):
            c = ws.cell(i, 11)
            c.hyperlink = photo_links[b.id]
            c.font = Font(**LINK_FONT)
    wm = sheets["meta"]
    for k, v in meta.items():
        wm.append([k, v])
    wm.column_dimensions["A"].width, wm.column_dimensions["B"].width = 34, 110
    for row in wm.iter_rows():
        row[0].font = Font(bold=True)
        row[1].alignment = Alignment(wrap_text=True, vertical="top")
    with atomic_path(out) as tmp:  # a killed export never leaves a broken deliverable
        wb.save(tmp)


def meta_rows(rows: list[Row], folder: str, version: str, local_note: str = "") -> dict:
    """`local_note` replaces the `посилання` row (the report folder's relative links)."""
    prices = [p for r in rows for p in r.prices]
    local = [p for p in prices if not p.on_drive]
    count = {s: sum(r.sheet == s for r in rows) for s in SHEETS[:4]}
    return {
        "Каталог книг": "WhatTheBook",
        "дата": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "версія": version,
        "Каталог": f"книг з ціною: {count['Каталог']}",
        "нема пропозицій": f"книг без жодного вживаного примірника на сайтах: {count['нема пропозицій']}",
        "перевірка": f"книг, що чекають рішення людини: {count['перевірка']}",
        "винятки": f"книг, що не оцінювались (комплекти, журнали, окремі томи): {count['винятки']}",
        "цін": f"{len(prices)} (USD {sum(p.a.currency == 'USD' for p in prices)}, "
               f"GBP {sum(p.a.currency == 'GBP' for p in prices)}, EUR {sum(p.a.currency == 'EUR' for p in prices)})",
        "посилання": local_note or (DRIVE_NOTE.format(folder=folder) if not local else
                      f"УВАГА: {len(local)} з {len(prices)} цін ще ведуть на локальні файли (file://), не на Google "
                      f"Drive: скриншоти ще не завантажено (`wtb upload`)"),
        "ціни": "Лише вживані примірники (без Kindle, e-book, аудіо). Число в клітинці = ціна, видима на скриншоті, "
                "у валюті сайту, без доставки.",
        "ціна середня": "Не рахується програмою (колонка H порожня). Колонка «валюта» показує валюти цін 1–3. "
                        "Якщо валюта одна: =AVERAGE(E2:G2). Якщо різні — спершу перевести в одну валюту.",
        "Примітки": "«видання не підтверджено»: видання визначене автоматично, не перевірене власником; "
                    "«пропозицій: N з 3»: знайдено менше трьох сайтів з вживаним примірником; "
                    "«рік у пропозиції не вказано»: продавець не вказав рік; «ціну … відхилено»: ціну знайдено, "
                    "але перевірка показала інше видання чи іншу книгу, тому цієї ціни в рядку немає.",
        "book_id": "Колонка J: ідентифікатор книги в робочій базі (work/state.db, output/index.html).",
    }


def export(store, sites: list[str], want: int, out: Path, folder: str = "", version: str = "") -> list[Row]:
    rows = collect(store, all_books(store), sites, want)
    write(rows, out, meta_rows(rows, folder, version))
    return rows


def check_workbook(path: Path, store, rows: list[Row], require_drive: bool = True) -> list[str]:
    """Re-open the saved workbook and check every price cell against the cache: numeric, the currency's
    number format, a hyperlink to that screenshot's Drive file, value = visible price; H empty; I = the
    currencies of E-G; every sheet present."""
    from openpyxl import load_workbook
    wb = load_workbook(path)
    problems = [f"sheet {s!r} missing" for s in SHEETS if s not in wb.sheetnames]
    want = {(r.book.id, p.col): p for r in rows for p in r.prices}
    seen = 0
    for name in SHEETS[:4]:
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        if [c.value for c in ws[1]][:len(HEAD)] != HEAD:
            problems.append(f"{name}: headers {[c.value for c in ws[1]]}")
        for row in ws.iter_rows(min_row=2):
            bid = row[9].value
            where = f"{name}!{row[0].row} ({bid})"
            if row[7].value is not None:
                problems.append(f"{where}: ціна середня is not empty")
            curs = []
            for k, cell in enumerate(row[4:7], 1):
                p = want.get((bid, k))
                if cell.value is None:
                    if p is not None:
                        problems.append(f"{cell.coordinate} {where}: empty, expected {p.a.visible_price}")
                    continue
                seen += 1
                if p is None:
                    problems.append(f"{cell.coordinate} {where}: unexpected price {cell.value}")
                    continue
                curs.append(p.a.currency)
                if not isinstance(cell.value, (int, float)):
                    problems.append(f"{cell.coordinate} {where}: not a number ({cell.value!r})")
                elif Decimal(str(cell.value)).quantize(Decimal("0.01")) != visible_amount(p.a.visible_price):
                    problems.append(f"{cell.coordinate} {where}: {cell.value} != visible price {p.a.visible_price!r}")
                if cell.number_format != number_format(p.a.currency):
                    problems.append(f"{cell.coordinate} {where}: format {cell.number_format!r} for {p.a.currency}")
                target = cell.hyperlink.target if cell.hyperlink else ""
                if target != p.link:
                    problems.append(f"{cell.coordinate} {where}: link {target!r} != {p.link!r}")
                elif require_drive and not DRIVE_LINK.match(target):
                    problems.append(f"{cell.coordinate} {where}: not a Drive link ({target[:60]})")
                d = drive_file(store, Path(p.a.screenshot))
                if require_drive and (d is None or not d.shared):
                    problems.append(f"{cell.coordinate} {where}: screenshot not uploaded and shared")
            expect_i = ", ".join(curs) if len(set(curs)) > 1 else (curs[0] if curs else None)
            if row[8].value != expect_i:
                problems.append(f"{where}: валюта {row[8].value!r} != {expect_i!r}")
    if seen != len(want):
        problems.append(f"{seen} price cells in the workbook, expected {len(want)}")
    return problems
