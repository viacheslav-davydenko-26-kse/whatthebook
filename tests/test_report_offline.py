"""The self-contained report folder (M8): offline, synthetic batch, scratch caches only."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest
from openpyxl import load_workbook
from PIL import Image
from typer.testing import CliRunner

from whatthebook.cli import app
from whatthebook.models import Book, SiteAttempt
from whatthebook.stages import batch as bt
from whatthebook.stages import export as ex
from whatthebook.stages import report as rp
from whatthebook.stages.offers import STAGE_PREFIX, VERSION
from whatthebook.store import Store

SITES = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]


def _jpg(path, shade):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.full((40, 60, 3), shade, dtype=np.uint8)).save(path)
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Batch `shelf` with 3 photos: book b1 (2 photos, 2 prices), b2 (1 photo, exception)."""
    monkeypatch.setenv("WTB_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("WTB_BATCHES_DIR", str(tmp_path / "batches"))
    folder = tmp_path / "batches" / "shelf" / "photos"
    paths = [_jpg(folder / f"{n}.jpg", 40 * n) for n in range(3)]
    ids = [bt.file_id(p) for p in paths]
    store = Store(tmp_path / "work" / "state.db")
    books = [Book(id="b1", photo_ids=ids[:2], photo_names=["0.jpg", "1.jpg"], author="A", title="First Book",
                  year=1990, status="auto"),
             Book(id="b2", photo_ids=[ids[2]], photo_names=["2.jpg"], author="B", title="Journal",
                  status="exception")]
    for site, price, cur in [("abebooks", "5.00", "USD"), ("amazon", "7.50", "GBP")]:
        shot = _jpg(tmp_path / "output" / "screens" / f"First_Book-{site}.jpg", 200)
        store.put("b1", STAGE_PREFIX + site, VERSION,
                  SiteAttempt(book_id="b1", site=site, status="ok", price=price, currency=cur, url=f"https://{site}/x",
                              screenshot=str(shot), visible_price=price))
    for site in SITES[2:]:
        store.put("b1", STAGE_PREFIX + site, VERSION, SiteAttempt(book_id="b1", site=site, status="none"))
    bt.register(store, "shelf", folder)
    bt.save_books(store, "shelf", books)
    reg = bt.registry(store, "shelf")
    reg["photos"] = {pid: {"id": f"P{k + 1:03d}", "name": f"{k}.jpg"} for k, pid in enumerate(ids)}
    reg["books"] = {"b1": "B001", "b2": "B002"}
    store.put_json("shelf", bt.STAGE, bt.VERSION, reg)
    return tmp_path, store, books


def _confirm(store, books):
    bt.record_gate(store, "shelf", "identify", bt.identify_fingerprint(books), {})
    bt.record_gate(store, "shelf", "capture", bt.capture_fingerprint(store, books, SITES, 3), {})


def _build(tmp_path, store, books):
    return rp.build(store, tmp_path / "batches" / "shelf" / "3-report", "shelf", books, SITES, 3, "test", day="2026-11-27")


def test_report_refuses_without_capture_gate(env):
    tmp_path, store, books = env
    bt.record_gate(store, "shelf", "identify", bt.identify_fingerprint(books), {})
    r = CliRunner().invoke(app, ["report", "shelf"])
    assert r.exit_code == 1 and "gate 'capture'" in r.output


def test_report_folder_layout_and_relative_links(env):
    tmp_path, store, books = env
    folder = _build(tmp_path, store, books)
    assert folder.name == "shelf_2026-11-27"
    assert sorted(p.name for p in (folder / "photos").glob("P*.jpg")) == ["P001.jpg", "P002.jpg", "P003.jpg"]
    assert sorted(p.name for p in (folder / "screenshots").iterdir()) == \
        ["B001_First_Book-abebooks.jpg", "B001_First_Book-amazon.jpg"]
    wb = load_workbook(folder / "table.xlsx")
    ws = wb["Каталог"]
    assert [c.value for c in ws[1]] == ex.HEAD + ["фото"]
    assert ws["K2"].value == "P001, P002"
    assert ws["E2"].hyperlink.target == "screenshots/B001_First_Book-abebooks.jpg"
    assert wb["винятки"]["K2"].value == "P003"
    page = (folder / "index.html").read_text()
    assert "http" not in page.split("<main>")[1].replace("https://abebooks/x", "").replace("https://amazon/x", "")
    # the exception has no screenshot: its photo is copied to exception_photos/ and column K links to it
    assert sorted(p.name for p in (folder / "exception_photos").iterdir()) == ["B002_P003.jpg"]
    assert wb["винятки"]["K2"].hyperlink.target == "exception_photos/B002_P003.jpg"
    assert ws["K2"].hyperlink is None  # a priced book links its screenshots, not its photos
    assert (folder / "exception_photos" / "B002_P003.jpg").read_bytes() == (folder / "photos" / "P003.jpg").read_bytes()
    problems, seen = rp.check_report(folder, store, SITES, 3)
    assert problems == [] and seen["price_cells"] == 2 and seen["xlsx_links"] == 3 and seen["photo_links"] == 1
    assert (tmp_path / "batches" / "shelf" / "3-report" / "shelf_2026-11-27.zip").is_file()


def test_extracted_zip_at_another_path_passes(env):
    tmp_path, store, books = env
    _build(tmp_path, store, books)
    dest = tmp_path / "elsewhere" / "deep"
    with zipfile.ZipFile(tmp_path / "batches" / "shelf" / "3-report" / "shelf_2026-11-27.zip") as z:
        z.extractall(dest)
    shutil.rmtree(tmp_path / "batches" / "shelf" / "3-report")  # nothing may point back to the original folder
    problems, _ = rp.check_report(dest / "shelf_2026-11-27", store, SITES, 3)
    assert problems == []


def test_check_finds_broken_absolute_and_tampered(env):
    tmp_path, store, books = env
    folder = _build(tmp_path, store, books)
    (folder / "screenshots" / "B001_First_Book-amazon.jpg").write_bytes(b"other")
    page = folder / "index.html"
    page.write_text(page.read_text().replace("</main>", '<img src="/etc/x.png"><a href="../out.html">x</a>'
                                                       '<img src="https://cdn.example/x.png"></main>'))
    wb = load_workbook(folder / "table.xlsx")
    wb["Каталог"]["E2"].hyperlink = "photos/missing.jpg"
    wb.save(folder / "table.xlsx")
    problems, _ = rp.check_report(folder, store, SITES, 3)
    text = "\n".join(problems)
    for needle in ("sha256 differs", "absolute path", "leaves the folder", "not relative", "missing",
                   "link 'photos/missing.jpg'"):
        assert needle in text, needle


def test_check_compares_screenshots_with_the_cache(env):
    tmp_path, store, books = env
    folder = _build(tmp_path, store, books)
    a = store.get("b1", STAGE_PREFIX + "amazon", VERSION, SiteAttempt)
    _jpg(Path(a.screenshot), 10)  # recaptured after the report was built
    problems, _ = rp.check_report(folder, store, SITES, 3)
    assert any("differs from the attempt's screenshot" in p for p in problems)


def test_table_equals_the_drive_catalogue_except_links_and_k(env):
    tmp_path, store, books = env
    folder = _build(tmp_path, store, books)
    drive = tmp_path / "catalogue.xlsx"
    rows = ex.collect(store, books, SITES, 3)
    ex.write(rows, drive, ex.meta_rows(rows, "", "test"))
    assert rp.diff_workbooks(folder / "table.xlsx", drive) == []
    wb = load_workbook(drive)
    wb["Каталог"]["C2"] = 1991
    wb.save(drive)
    assert rp.diff_workbooks(folder / "table.xlsx", drive) == ["Каталог: book b1 differs in ['рік']"]


def test_confirm_report_records_and_goes_stale(env):
    tmp_path, store, books = env
    _confirm(store, books)
    r = CliRunner().invoke(app, ["report", "shelf", "--day", "2026-11-27"])
    assert r.exit_code == 0, r.output
    r = CliRunner().invoke(app, ["confirm", "report", "shelf"], input="n\n")
    assert r.exit_code == 1 and bt.gate(store, "shelf", "report") is None
    r = CliRunner().invoke(app, ["confirm", "report", "shelf"], input="y\n")
    assert r.exit_code == 0, r.output
    g = bt.gate(store, "shelf", "report")
    assert g["counts"]["screenshots"] == 2 and g["counts"]["folder"] == "shelf_2026-11-27"
    assert "report    done" in CliRunner().invoke(app, ["status", "shelf"]).output
    # a book changes after the report: gate 2.1 goes stale, so the report refuses until it is confirmed again
    b1 = books[0].model_copy(update={"year": 1991})
    bt.save_books(store, "shelf", [b1, books[1]])
    r = CliRunner().invoke(app, ["confirm", "report", "shelf"], input="y\n")
    assert r.exit_code == 1 and "gate 'identify'" in r.output
    _confirm(store, [b1, books[1]])
    r = CliRunner().invoke(app, ["confirm", "report", "shelf"], input="y\n")
    assert r.exit_code == 1 and "built before the last change" in r.output


def test_manifest_lists_every_file(env):
    tmp_path, store, books = env
    folder = _build(tmp_path, store, books)
    man = json.loads((folder / "manifest.json").read_text())
    assert man["counts"]["photos"] == 3 and man["counts"]["screenshots"] == 2
    shots = [f for f in man["files"] if f["kind"] == "screenshot"]
    assert {(f["book"], f["site"], f["col"]) for f in shots} == {("B001", "abebooks", 1), ("B001", "amazon", 2)}


def test_every_book_without_a_screenshot_gets_its_photos_linked(env):
    tmp_path, store, books = env
    for site in SITES[:2]:  # b1 loses both prices: every site searched, nothing qualified
        store.put("b1", STAGE_PREFIX + site, VERSION, SiteAttempt(book_id="b1", site=site, status="none"))
    folder = _build(tmp_path, store, books)
    assert not (folder / "screenshots").exists()
    assert sorted(p.name for p in (folder / "exception_photos").iterdir()) == \
        ["B001_P001.jpg", "B001_P002.jpg", "B002_P003.jpg"]
    wb = load_workbook(folder / "table.xlsx")
    assert wb["нема пропозицій"]["K2"].value == "P001, P002"
    assert wb["нема пропозицій"]["K2"].hyperlink.target == "exception_photos/B001_P001.jpg"
    assert wb["винятки"]["K2"].hyperlink.target == "exception_photos/B002_P003.jpg"
    man = json.loads((folder / "manifest.json").read_text())
    assert man["counts"]["exception_photos"] == 3
    assert {(f["book"], f["photo"]) for f in man["files"] if f["kind"] == "exception_photo"} == \
        {("B001", "P001"), ("B001", "P002"), ("B002", "P003")}
    problems, seen = rp.check_report(folder, store, SITES, 3)
    assert problems == [] and seen["photo_links"] == 2
    # a missing or wrong photo link is caught
    wb["нема пропозицій"]["K2"].hyperlink = None
    wb["винятки"]["K2"].hyperlink = "exception_photos/B001_P001.jpg"
    wb.save(folder / "table.xlsx")
    text = "\n".join(rp.check_report(folder, store, SITES, 3)[0])
    assert "нема пропозицій!K2 (b1): photo link ''" in text and "винятки!K2 (b2): photo link" in text
