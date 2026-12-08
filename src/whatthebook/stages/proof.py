"""Proof sheet (before M5): checks, independently of the capture code, that every price links to a
screenshot of the same book that shows that same price, and lays it out for a human to confirm.

Independent evidence per priced screenshot (offline, cached in work/state.db under "proof"):
- the red outline drawn at capture is found in the image pixels (not the DOM);
- OCR (RapidOCR, local) reads the price inside the outline and must equal the cell value;
- OCR of the page area around it must contain the book's title words;
- the file is the one the cached attempt names, and its name is <book slug>-<Site>-<price column>.

`output/offers/proof.xlsx`:
- `Каталог (демо)`: the M5 table with local links (E-G open the screenshot); after writing, the file is
  read back and every link is followed to its screenshot (book, price and OCR must agree);
- `Перевірка цін`: one row per price with the owner's photo, the page crop, the price crop, every check,
  and a `Ваш висновок` column; `wtb proof import` turns a "✗" verdict into a price exception (any text that reads as
  neither accept nor reject stops the import), and a book
  whose prices are all accepted counts as edition-confirmed (its note "видання не підтверджено" goes)."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..fsutil import atomic_path
from ..models import Book, Photo, SiteAttempt
from ..textutil import fold
from . import ingest as ingest_stage
from .index import SITE_NAMES, book_attempts
from .offers import book_slugs

STAGE, VERSION = "proof", 1
SITE_FILE = {"abebooks": "AbeBooks", "amazon": "Amazon", "ebay": "eBay", "worldofbooks": "WorldofBooks",
             "thriftbooks": "ThriftBooks"}
VERDICTS = ["✓ так", "✗ не та книга", "✗ не та ціна", "✗ не те видання", "✗ інше"]
STOP = {"the", "and", "of", "a", "an", "in", "on", "to", "for", "der", "die", "das", "und", "von", "w", "i", "z"}


# ---------------------------------------------------------------- image checks

def find_outline(img: np.ndarray) -> tuple[int, int, int, int] | None:
    """The 3 px #d00 outline drawn around the checked price: the largest rectangular hole in the red mask."""
    b, g, r = (img[:, :, i].astype(int) for i in range(3))
    m = ((r > 150) & (g < 90) & (b < 90) & (r - g > 110) & (r - b > 110)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    cs, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for i, c in enumerate(cs):
        if hier is None or hier[0][i][3] < 0:
            continue  # only holes: the inside of a closed outline
        x, y, w, h = cv2.boundingRect(c)
        if w >= 20 and h >= 12 and cv2.contourArea(c) / (w * h) > 0.92 and (best is None or w * h > best[2] * best[3]):
            best = (x, y, w, h)
    return best


def price_numbers(text: str) -> set[str]:
    """Numbers an OCR text shows as a price, normalised to cents digits ("$10 00" / "$1000" -> "1000")."""
    out = set()
    for m in re.finditer(r"\d[\d\s.,']*\d|\d", text):
        tok = m.group(0)
        dec = re.search(r"[.,](\d{2})$", tok.replace(" ", ""))
        digits = re.sub(r"\D", "", tok)
        out.add(digits.lstrip("0") or "0")
        if not dec:
            out.add((digits + "00").lstrip("0"))  # "£19" for 19.00
    return out


def cents(value: str) -> str:
    return re.sub(r"\D", "", f"{float(value):.2f}").lstrip("0") or "0"


def title_words(title: str) -> list[str]:
    main = re.split(r"[:(\[]", title)[0]
    return [w for w in fold(main).split() if len(w) > 1 and w not in STOP]


def title_found(title: str, text: str) -> float:
    words = title_words(title)
    t = set(fold(text).split())
    return sum(w in t for w in words) / len(words) if words else 0.0


def crops(img: np.ndarray, rect) -> tuple[np.ndarray, np.ndarray]:
    """(price crop, page crop around it: title, cover and price on every site layout seen)."""
    H, W = img.shape[:2]
    x, y, w, h = rect
    price = img[max(0, y - 12):y + h + 12, max(0, x - 12):x + w + 12]
    page = img[max(0, y - 380):min(H, y + h + 140), max(0, x - 1000):min(W, x + w + 400)]
    return price, page


@dataclass
class Proof:
    file: str
    sha: str
    outline: tuple | None = None
    price_ocr: str = ""
    price_match: bool = False
    title_ocr: str = ""
    title_score: float = 0.0
    issues: list[str] = field(default_factory=list)


def _ocr_texts(ocr, img) -> str:
    r = ocr(img)
    return " ".join(r.txts or ()) if r is not None and r.txts else ""


def _ocr_tiles(ocr, img) -> str:
    """OCR a whole screenshot in overlapping tiles (one pass over 1916 px often finds nothing)."""
    H, W = img.shape[:2]
    out = []
    for y0 in range(0, H, 450):
        for x0 in range(0, W, 800):
            out.append(_ocr_texts(ocr, img[y0:min(H, y0 + 520), x0:min(W, x0 + 900)]))
    return " ".join(out)


def check_screenshot(path: Path, value: str, title: str, ocr) -> Proof:
    data = path.read_bytes()
    p = Proof(file=str(path), sha=hashlib.sha256(data).hexdigest()[:16])
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    rect = find_outline(img)
    p.outline = rect
    want = cents(value)
    if rect is None:
        p.issues.append("ціна не обведена на скриншоті")
        texts = _ocr_tiles(ocr, img)  # whole page: the price may still be visible, just not outlined
        p.price_ocr = ""
        p.price_match = want in price_numbers(texts)
        p.title_ocr, p.title_score = texts[:400], title_found(title, texts)
    else:
        x, y, w, h = rect
        for pad, fx in [(12, 1.5), (40, 1.5), (4, 2.0), (20, 1.0)]:  # small crops OCR better at some scales
            c = img[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
            t = _ocr_texts(ocr, cv2.resize(c, None, fx=fx, fy=fx, interpolation=cv2.INTER_CUBIC))
            if t and not p.price_ocr:
                p.price_ocr = t
            if want in price_numbers(t):
                p.price_ocr, p.price_match = t, True
                break
        _, page = crops(img, rect)
        texts = _ocr_texts(ocr, page)
        p.title_ocr, p.title_score = texts[:400], title_found(title, texts)
        if p.title_score < 0.6:  # the title may sit further away (Amazon: panel header, product page left)
            texts = _ocr_tiles(ocr, img)
            if title_found(title, texts) > p.title_score:
                p.title_ocr, p.title_score = texts[:400], title_found(title, texts)
    if not p.price_match:
        p.issues.append(f"OCR не бачить {value} у {'обведенні' if rect else 'скриншоті'}")
    if p.title_score < 0.6:
        p.issues.append(f"назва на скриншоті не прочитана ({p.title_score:.0%} слів)")
    return p


# ---------------------------------------------------------------- data

@dataclass
class PriceRow:
    book: Book
    n: int  # catalogue row number
    col: int  # 1..3 = ціна 1..3
    a: SiteAttempt
    proof: Proof | None = None
    link_issues: list[str] = field(default_factory=list)

    @property
    def issues(self) -> list[str]:
        return self.link_issues + (self.proof.issues if self.proof else ["не перевірено"])


def collect(store, books: list[Book], sites: list[str], want: int, screens: Path | None = None) -> list[PriceRow]:
    """One row per price in use. `screens`: the folder every screenshot must be in (the proof sheet's own
    screens/, e.g. batches/<batch>/2-capture/screens)."""
    slugs = book_slugs(books)
    rows = []
    for n, b in enumerate(books, 1):
        used = [a for _, a, role in book_attempts(store, b, sites, want) if role == "used"]
        for col, a in enumerate(used, 1):
            r = PriceRow(b, n, col, a)
            p = Path(a.screenshot)
            if not p.exists():
                r.link_issues.append("файл скриншота не існує")
            if p.parent.name != "screens" or (screens is not None and p.parent.resolve() != screens.resolve()):
                r.link_issues.append(f"скриншот не в {screens or 'screens/'}")
            expect = f"{slugs[b.id]}-{SITE_FILE.get(a.site, a.site)}-{col}.jpg"
            if p.name != expect:
                r.link_issues.append(f"ім'я файлу {p.name} ≠ {expect}")
            if a.book_id != b.id:
                r.link_issues.append("спроба належить іншій книзі")
            rows.append(r)
    return rows


def run_proofs(store, rows: list[PriceRow], log=print) -> None:
    """OCR each screenshot once; cached by (book, site) + file hash, so a re-run is instant."""
    ocr = None
    for i, r in enumerate(rows, 1):
        p = Path(r.a.screenshot)
        if not p.exists():
            continue
        key = f"{r.book.id}:{r.a.site}"
        sha = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        cached = store.get_json(key, STAGE, VERSION)
        if cached and cached.get("sha") == sha and cached.get("value") == r.a.price:
            r.proof = Proof(**{k: v for k, v in cached.items() if k != "value"})
            continue
        if ocr is None:
            import logging
            from rapidocr import RapidOCR
            ocr = RapidOCR()
            # after creating it: RapidOCR sets up its own logger (INFO, coloured) in the constructor, and
            # warns "text detection result is empty" for every blank tile of _ocr_tiles (normal)
            logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        r.proof = check_screenshot(p, r.a.price, r.book.title, ocr)
        store.put_json(key, STAGE, VERSION, {**r.proof.__dict__, "value": r.a.price})
        log(f"[{i}/{len(rows)}] {p.name}: {'ok' if not r.proof.issues else '; '.join(r.proof.issues)}")


# ---------------------------------------------------------------- workbook

CUR_FMT = {"USD": '[$$-409]#,##0.00', "GBP": '[$£-809]#,##0.00', "EUR": '#,##0.00 [$€-x-euro2]',
           "PLN": '#,##0.00 [$zł-415]', "CAD": '[$CA$-1009]#,##0.00', "AUD": '[$AU$-C09]#,##0.00'}


def _thumb(src: np.ndarray, out: Path, max_w: int, max_h: int) -> Path:
    h, w = src.shape[:2]
    s = min(max_w / w, max_h / h, 1.0)
    img = cv2.resize(src, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return out


def currencies(attempts) -> str:
    """Column I `валюта`: one code when all prices share it ("USD"), else the codes of E-G in order."""
    codes = [a.currency for a in attempts]
    return codes[0] if len(set(codes)) == 1 else ", ".join(codes)


def _verdict(store, a: SiteAttempt) -> tuple[str, str]:
    """The owner's cached verdict for this offer, so a rebuild keeps what was filled in."""
    from ..models import PriceVerdict
    from .offers import VERDICT_PREFIX, VERDICT_VERSION
    v = store.get_any(a.book_id, VERDICT_PREFIX + a.site, VERDICT_VERSION, PriceVerdict)
    if v is None or (v.price, v.currency, v.url) != (a.price, a.currency, a.url):
        return "", ""
    return v.verdict, v.comment


def write_workbook(store, books: list[Book], rows: list[PriceRow], all_books: list[Book], out_xlsx: Path,
                   notes: dict[str, str]) -> None:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    base = out_xlsx.parent
    img_dir = base / "proof"
    wb = Workbook()
    bold, wrap = Font(bold=True), Alignment(wrap_text=True, vertical="top")
    red, green = PatternFill("solid", fgColor="FDE2E1"), PatternFill("solid", fgColor="E3F4E6")

    # --- summary
    ws0 = wb.active
    ws0.title = "Підсумок"
    bad = [r for r in rows if r.issues]
    lines = [
        ("Перевірка скриншотів перед M5", ""),
        ("Цін у таблиці", len(rows)),
        ("Посилання веде на файл цієї книги з номером колонки", sum(not r.link_issues for r in rows)),
        ("Червона рамка знайдена на скриншоті", sum(bool(r.proof and r.proof.outline) for r in rows)),
        ("OCR читає в рамці ту саму ціну, що в клітинці", sum(bool(r.proof and r.proof.price_match) for r in rows)),
        ("OCR читає назву книги біля ціни (≥ 60% слів)", sum(bool(r.proof and r.proof.title_score >= 0.6) for r in rows)),
        ("ISBN на сторінці (перевірка під час захоплення)", sum(bool(r.a.checks.get("edition_ok")) and bool(r.book.isbn) for r in rows)),
        ("Потребують погляду людини", len(bad)),
        ("", ""),
        ("Як перевіряти", "Аркуш «Перевірка цін»: фото власника ↔ сторінка магазину ↔ обведена ціна ↔ число в клітинці. "
                          "Рядки з проблемами — червоні, вгорі. Колонка «Ваш висновок»: оберіть ✓ або ✗; "
                          "✓ так (або «так», «ok») — прийняти; ✗ … (або «x», «ні …») — відхилити; інший текст програма не прийме. "
                          "Потім `uv run wtb proof import`: ✗ стає винятком (ціна не піде в каталог); якщо всі ціни книги "
                          "прийнято, видання вважається підтвердженим власником і примітка «видання не "
                          "підтверджено» зникає. Висновки зберігаються: перебудова аркуша їх не стирає."),
        ("Каталог (демо)", "Так виглядатиме таблиця M5. Клітинки ціна 1–3 відкривають локальний скриншот "
                           "(у M5 — посилання на Google Drive). Після запису файл перечитано: кожне посилання "
                           "веде на скриншот тієї ж книги з тією ж ціною."),
        ("ціна середня", "Не рахується програмою (колонка H порожня). Ціни 1–3 — числа у валюті сайту; колонка "
                         "«валюта» показує валюти. Якщо валюта одна: =AVERAGE(E2:G2). Якщо різні — спершу "
                         "перевести в одну валюту."),
    ]
    for k, v in lines:
        ws0.append([k, v])
    ws0["A1"].font = Font(bold=True, size=14)
    ws0.column_dimensions["A"].width, ws0.column_dimensions["B"].width = 52, 110
    for row in ws0.iter_rows(min_row=2):
        for c in row:
            c.alignment = wrap
    if bad:
        ws0.append([])
        ws0.append(["Проблеми", ""])
        ws0.cell(ws0.max_row, 1).font = bold
        for r in bad:
            ws0.append([f"{r.n}. {r.book.title[:60]} · {SITE_NAMES.get(r.a.site)} · ціна {r.col}", "; ".join(r.issues)])

    # --- catalogue demo (M5 layout, local links)
    ws = wb.create_sheet("Каталог (демо)")
    # H stays empty: the average is left to people (owner, 2026-11-27); I lists the currencies of E-G so a
    # single-currency row can be averaged directly with =AVERAGE(E2:G2)
    ws.append(["Примітка", "Автор, назва", "рік", "кількість", "ціна 1", "ціна 2", "ціна 3", "ціна середня",
               "валюта", "автоперевірка", "book_id"])
    by_book: dict[str, list[PriceRow]] = {}
    for r in rows:
        by_book.setdefault(r.book.id, []).append(r)
    for b in books:
        prs = by_book.get(b.id, [])
        if not prs:
            continue
        year = b.year or ""  # a number: uncertainty is the row's note (owner, 2026-11-27)
        ws.append([notes.get(b.id, ""), f"{b.author}. {b.title}" if b.author else b.title, year, b.quantity,
                   None, None, None, None, currencies(r.a for r in prs), "", b.id])
        i = ws.max_row
        for r in prs:
            c = ws.cell(i, 4 + r.col, float(r.a.price))
            c.number_format = CUR_FMT.get(r.a.currency, f'#,##0.00 "{r.a.currency}"')
            c.hyperlink = Path(os.path.relpath(Path(r.a.screenshot).resolve(), base.resolve())).as_posix()
            c.font = Font(color="0B57D0", underline="single")
        issues = [f"ціна {r.col}: {'; '.join(r.issues)}" for r in prs if r.issues]
        ws.cell(i, 10, "✓" if not issues else " | ".join(issues))
        ws.cell(i, 10).fill = green if not issues else red
    for col, w in zip("ABCDEFGHIJK", [24, 60, 8, 9, 13, 13, 13, 14, 12, 50, 14]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    for c in ws[1]:
        c.font = bold

    # --- one row per price, with images
    wp = wb.create_sheet("Перевірка цін")
    head = ["№", "Автор, назва", "ISBN", "колонка", "сайт", "ціна в клітинці", "OCR у рамці", "ціна з DOM",
            "посилання → файл", "рамка", "ціна збігається (OCR)", "назва (OCR)", "ISBN на сторінці",
            "обкладинка (inliers)", "проблеми", "Ваш висновок", "коментар", "фото власника", "сторінка магазину",
            "обведена ціна", "скриншот", "book_id", "site"]
    wp.append(head)
    dv = DataValidation(type="list", formula1='"' + ",".join(VERDICTS) + '"', allow_blank=True)
    wp.add_data_validation(dv)
    photo_cache: dict[str, Path] = {}
    order = sorted(rows, key=lambda r: (not r.issues, r.n, r.col))  # problems first
    for r in order:
        pf = r.proof
        rel = Path(os.path.relpath(Path(r.a.screenshot).resolve(), base.resolve())).as_posix()
        wp.append([r.n, f"{r.book.author}. {r.book.title}", r.book.isbn or "—", f"ціна {r.col}",
                   SITE_NAMES.get(r.a.site, r.a.site), float(r.a.price), pf.price_ocr if pf else "",
                   r.a.visible_price, "✓" if not r.link_issues else "; ".join(r.link_issues),
                   "✓" if pf and pf.outline else "✗", "✓" if pf and pf.price_match else "✗",
                   f"{pf.title_score:.0%}" if pf else "", ("✓" if r.a.checks.get("edition_ok") else "✗") if r.book.isbn else "немає ISBN",
                   "" if r.a.cover_inliers is None else r.a.cover_inliers, "; ".join(r.issues) or "—",
                   *_verdict(store, r.a), None, None, None, "відкрити", r.book.id, r.a.site])
        i = wp.max_row
        wp.cell(i, 6).number_format = CUR_FMT.get(r.a.currency, f'#,##0.00 "{r.a.currency}"')
        wp.cell(i, 21).hyperlink = rel
        wp.cell(i, 21).font = Font(color="0B57D0", underline="single")
        dv.add(wp.cell(i, 16))
        fill = red if r.issues else green
        for c in (15, 16):
            wp.cell(i, c).fill = fill
        for c in wp[i]:
            c.alignment = wrap
        # images
        stem = Path(r.a.screenshot).stem
        if r.book.photo_ids:
            pid = r.book.photo_ids[0].split("#")[0]
            if pid not in photo_cache:
                ph = store.get(pid, ingest_stage.STAGE, ingest_stage.VERSION, Photo)
                src = cv2.imread(ph.norm_path) if ph else None
                if src is not None:
                    photo_cache[pid] = _thumb(src, img_dir / f"photo_{pid}.jpg", 150, 200)
            if pid in photo_cache:
                wp.add_image(XLImage(str(photo_cache[pid])), f"R{i}")
        img = cv2.imread(r.a.screenshot)
        if img is not None:
            rect = pf.outline if pf and pf.outline else None
            if rect:
                price_c, page_c = crops(img, rect)
            else:
                price_c, page_c = img[0:1, 0:1], img
            wp.add_image(XLImage(str(_thumb(page_c, img_dir / f"{stem}_page.jpg", 640, 200))), f"S{i}")
            if rect:
                wp.add_image(XLImage(str(_thumb(price_c, img_dir / f"{stem}_price.jpg", 300, 80))), f"T{i}")
        wp.row_dimensions[i].height = 155
    widths = [5, 34, 15, 8, 12, 11, 16, 14, 12, 7, 10, 9, 10, 9, 30, 16, 18, 22, 92, 43, 9, 14, 12]
    for k, w in enumerate(widths, 1):
        wp.column_dimensions[wp.cell(1, k).column_letter].width = w
    for c in wp[1]:
        c.font, c.alignment = bold, wrap
    wp.freeze_panes = "C2"
    wp.auto_filter.ref = f"A1:{wp.cell(1, len(head)).column_letter}{wp.max_row}"
    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    with atomic_path(out_xlsx) as tmp:
        wb.save(tmp)


def readback(out_xlsx: Path, store, rows: list[PriceRow]) -> list[str]:
    """Open the saved workbook as a user would and follow every price link in `Каталог (демо)`: the file
    must exist, belong to the row's book, and its cached attempt and OCR must show the cell's value."""
    from openpyxl import load_workbook
    ws = load_workbook(out_xlsx)["Каталог (демо)"]
    by_file = {Path(r.a.screenshot).resolve(): r for r in rows}
    problems, n = [], 0
    for row in ws.iter_rows(min_row=2):
        book_id = row[10].value
        for cell in row[4:7]:
            if cell.value is None:
                continue
            n += 1
            target = (out_xlsx.parent / cell.hyperlink.target).resolve() if cell.hyperlink else None
            r = by_file.get(target) if target else None
            where = f"{cell.coordinate} ({book_id})"
            if target is None or not target.exists():
                problems.append(f"{where}: посилання не веде на файл")
            elif r is None:
                problems.append(f"{where}: файл {target.name} не належить жодній ціні")
            elif r.book.id != book_id:
                problems.append(f"{where}: файл {target.name} іншої книги ({r.book.id})")
            elif f"{float(r.a.price):.2f}" != f"{cell.value:.2f}":
                problems.append(f"{where}: клітинка {cell.value} ≠ ціна спроби {r.a.price}")
            elif not (r.proof and r.proof.price_match):
                problems.append(f"{where}: OCR не підтверджує {cell.value} на {target.name}")
    if n != len(rows):
        problems.append(f"у таблиці {n} цін, очікувалось {len(rows)}")
    return problems
