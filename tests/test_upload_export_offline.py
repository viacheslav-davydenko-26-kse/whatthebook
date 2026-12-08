"""Offline tests for stage 7 (Drive upload through a fake rclone) and stage 8 (golden workbook)."""

import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from whatthebook.models import Book, DriveFile, SiteAttempt
from whatthebook.stages import export as ex
from whatthebook.stages import upload as up
from whatthebook.stages.offers import STAGE_PREFIX, VERSION
from whatthebook.store import Store

GOLDEN = Path(__file__).parent / "fixtures" / "export_golden.json"
SITES = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]


class FakeDrive(up.Rclone):
    """In-memory Drive folder tree with rclone's lsjson shape."""

    def __init__(self):
        super().__init__("wtb")
        self.dirs: dict[str, dict] = {}
        self.files: dict[str, dict[str, dict]] = {}
        self.links: list[str] = []
        self.n = 0

    def _id(self) -> str:
        self.n += 1
        return f"FILEID{self.n:06d}xyz"

    def lsjson(self, *parts, dirs_only=False):
        if dirs_only:
            return list(self.dirs.values())
        return list(self.files.get(parts[0], {}).values())

    def mkdir(self, *parts):
        self.dirs.setdefault(parts[0], {"Name": parts[0], "ID": self._id(), "IsDir": True})
        self.files.setdefault(parts[0], {})

    def _put(self, src: Path, folder: str, name: str):
        old = self.files[folder].get(name)
        self.files[folder][name] = {"Name": name, "ID": old["ID"] if old else self._id(),
                                    "Hashes": {"sha256": up.sha256(src)}}

    def copy_files(self, src_dir, names, *dst):
        for n in names:
            self._put(Path(src_dir) / n, dst[0], n)

    def copyto(self, src, *dst):
        self._put(Path(src), dst[0], dst[1])

    def link(self, *parts):
        self.links.append("/".join(parts))
        return "https://drive.google.com/open?id=x"


def _jpg(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xd8" + content)
    return path


def test_upload_is_keyed_by_sha_and_never_overwrites(tmp_path):
    store = Store(tmp_path / "state.db")
    drive = FakeDrive()
    a = _jpg(tmp_path / "screens" / "A-AbeBooks-1.jpg", b"a")
    b = _jpg(tmp_path / "screens" / "B-eBay-1.jpg", b"b")
    r = up.upload(store, drive, [a], "Shots {date}", share=False, log=lambda m: None)
    assert r.uploaded == ["A-AbeBooks-1.jpg"] and not r.shared and not r.problems
    first = up.drive_file(store, a)
    assert first and not first.shared and ex.DRIVE_LINK.match(first.web_view_link)
    r = up.upload(store, drive, [a, b], "Shots {date}", share=True, log=lambda m: None)
    assert r.cached == 1 and r.uploaded == ["B-eBay-1.jpg"] and sorted(r.shared) == ["A-AbeBooks-1.jpg", "B-eBay-1.jpg"]
    assert len(drive.dirs) == 1  # the subfolder is created once
    # a recapture with the same name: uploaded under a new name, the linked file is untouched
    _jpg(a, b"a2")
    r = up.upload(store, drive, [a], "Shots {date}", share=True, log=lambda m: None)
    assert len(r.uploaded) == 1 and r.uploaded[0].startswith("A-AbeBooks-1-")
    assert up.drive_file(store, a).file_id != first.file_id
    folder = next(iter(drive.files.values()))
    assert folder["A-AbeBooks-1.jpg"]["ID"] == first.file_id
    # a nothing-to-do run uploads and shares nothing
    r = up.upload(store, drive, [a, b], "Shots {date}", share=True, log=lambda m: None)
    assert (r.uploaded, r.shared, r.cached) == ([], [], 2)


def test_upload_adopts_identical_file_and_rejects_bad_hash(tmp_path):
    store = Store(tmp_path / "state.db")
    drive = FakeDrive()
    a = _jpg(tmp_path / "s" / "A.jpg", b"a")
    drive.mkdir("Shots")
    store.put_json(up.FOLDER_ITEM, up.FOLDER_STAGE, up.VERSION, {"name": "Shots", "id": drive.dirs["Shots"]["ID"]})
    drive.copy_files(a.parent, ["A.jpg"], "Shots")
    r = up.upload(store, drive, [a], "x", share=False, log=lambda m: None)
    assert r.adopted == ["A.jpg"] and not r.uploaded
    c = _jpg(tmp_path / "s" / "C.jpg", b"c")
    orig = drive.copy_files
    drive.copy_files = lambda src, names, *dst: [orig(src, names, *dst),
                                                 drive.files["Shots"]["C.jpg"].update(Hashes={"sha256": "bad"})]
    r = up.upload(store, drive, [c], "x", share=True, log=lambda m: None)
    assert r.problems and up.drive_file(store, c) is None  # a corrupt upload is never linked


def test_public_permission_reading():
    assert up.is_anyone_reader([{"type": "user", "role": "owner"}, {"type": "anyone", "role": "reader"}])
    assert up.is_anyone_reader([{"type": "user", "role": "owner"}]) is False
    assert up.is_anyone_reader(None) is None


def test_visible_amount():
    cases = {"US$ 4.54": "4.54", "$20 . 00": "20.00", "Acceptable $8.19": "8.19", "EUR 8.90or Best Offer": "8.90",
             "£1,234.56": "1234.56", "12,50 €": "12.50", "Regular price £18.99": "18.99", "US $10.70": "10.70"}
    for text, want in cases.items():
        assert str(ex.visible_amount(text)) == want, text
    assert ex.visible_amount("Price unavailable") is None


def _attempt(book, site, price, cur, visible, shot, status="ok", notes=()):
    return SiteAttempt(book_id=book, site=site, status=status, price=price, currency=cur, visible_price=visible,
                       screenshot=str(shot), url=f"https://{site}.example/{book}", notes=list(notes))


def _fixture(tmp_path) -> Store:
    store = Store(tmp_path / "state.db")
    books = [
        Book(id="b1", photo_ids=["p1"], author="Elio Vittorini", title="Conversations in Sicily", year=2004,
             year_certain=True, status="auto"),
        Book(id="b2", photo_ids=["p2"], author="G. B. Shaw", title="The Perfect Wagnerite", year=2012, status="auto_flagged"),
        Book(id="b3", photo_ids=["p3"], author="T. Konwicki", title="Zorze wieczorne", year=1991, status="auto", quantity=2),
        Book(id="b4", photo_ids=["p4"], author="Eduard Mörike", title="Werke", volumes="4-6 (stray volume)",
             status="exception", reasons=["review: exception (added) (stray volume in the Heine photo)"]),
        Book(id="b5", photo_ids=["p5"], title="Unknown", status="pending_review"),
    ]
    store.put_json("_all", ex.BOOKS_STAGE, ex.BOOKS_VERSION, [b.model_dump(mode="json") for b in books])
    s = tmp_path / "screens"
    atts = [
        _attempt("b1", "abebooks", "1.65", "USD", "US$ 1.65", _jpg(s / "C-AbeBooks-1.jpg", b"1")),
        _attempt("b1", "amazon", "3.38", "USD", "$3 . 38", _jpg(s / "C-Amazon-2.jpg", b"2")),
        _attempt("b1", "ebay", "3.80", "GBP", "£3.80", _jpg(s / "C-eBay-3.jpg", b"3")),
        _attempt("b2", "abebooks", "7.00", "USD", "US$ 7.00", tmp_path / "rejected" / "W-AbeBooks-1.jpg",
                 status="exception", notes=["exception: visual audit: Brentano's 1911 copy (wrong edition)"]),
        _attempt("b2", "amazon", "", "", "", "", status="none"),
        _attempt("b2", "ebay", "8.90", "EUR", "EUR 8.90or Best Offer", _jpg(s / "W-eBay-1.jpg", b"4")),
        _attempt("b2", "worldofbooks", "", "", "", "", status="none"),
        _attempt("b2", "thriftbooks", "", "", "", "", status="none"),
    ] + [_attempt("b3", site, "", "", "", "", status="none") for site in SITES]
    for a in atts:
        store.put(a.book_id, STAGE_PREFIX + a.site, VERSION, a, status=a.status)
    for i, a in enumerate(x for x in atts if x.status == "ok"):  # all but the last on Drive
        if i < 3:
            h = up.sha256(Path(a.screenshot))
            store.put(h, up.STAGE, up.VERSION, DriveFile(screenshot_sha256=h, file_id=f"1AbCdEfGhIjK{i}",
                                                         name=Path(a.screenshot).name, remote_path="wtb:x",
                                                         shared=True))
    return store


def snapshot(path: Path) -> dict:
    """Values, number formats, hyperlinks, sheet names and widths; local links reduced to the file name."""
    wb = load_workbook(path)
    out = {}
    for ws in wb:
        rows = []
        for row in ws.iter_rows():
            if ws.title == "meta" and row[0].value == "дата":
                continue
            cells = []
            for c in row:
                link = c.hyperlink.target if c.hyperlink else None
                if link and link.startswith("file://"):
                    link = "file://.../" + link.rsplit("/", 1)[-1]
                cells.append([c.value, c.number_format if isinstance(c.value, float) else None, link])
            rows.append(cells)
        out[ws.title] = {"freeze": ws.freeze_panes, "rows": rows,
                         "widths": {k: round(d.width, 2) for k, d in sorted(ws.column_dimensions.items())}}
    return out


def test_export_golden(tmp_path):
    store = _fixture(tmp_path)
    out = tmp_path / "catalogue.xlsx"
    rows = ex.export(store, SITES, 3, out, folder="Shots", version="test")
    snap = json.loads(json.dumps(snapshot(out), ensure_ascii=False))
    if not GOLDEN.exists():  # first run: write the golden file, then review it by eye
        GOLDEN.write_text(json.dumps(snap, ensure_ascii=False, indent=1))
        pytest.skip("golden file written")
    assert snap == json.loads(GOLDEN.read_text())
    assert load_workbook(out).sheetnames == ex.SHEETS
    # the checker: local link for the one screenshot not uploaded, nothing else
    problems = ex.check_workbook(out, store, rows)
    assert len(problems) == 2 and all("W-eBay-1" in p or "not uploaded" in p or "Drive" in p for p in problems)
    assert ex.check_workbook(out, store, rows, require_drive=False) == []


def test_cell_value_must_equal_visible_price():
    a = SiteAttempt(book_id="b", site="ebay", status="ok", price="8.90", currency="EUR", visible_price="EUR 9.80")
    with pytest.raises(ValueError):
        ex.cell_value(a)


# --- upload progress (a fake rclone binary: prints what `rclone copy -v` prints) -------------------------

RCLONE_V = """2026/12/08 16:56:02 INFO  : Starting bandwidth limiter at 400Ki Byte/s
2026/12/08 16:56:04 INFO  : B001/a.jpg: Copied (new)
2026/12/08 16:56:05 NOTICE: Failed to copy B002/b.jpg: googleapi: Error 403: Rate Limit Exceeded
2026/12/08 16:56:06 INFO  :   878.906 KiB / 1.2 MiB, 70%, 434.461 KiB/s, ETA 1s
2026/12/08 16:56:07 INFO  : B002/b.jpg: Copied (new)
"""


def _fake_rclone(tmp_path, code=0):
    out = tmp_path / "rclone_out.txt"
    out.write_text(RCLONE_V)
    exe = tmp_path / "rclone"
    exe.write_text(f"#!/bin/sh\ncat {out} >&2\nexit {code}\n")
    exe.chmod(0o755)
    return str(exe)


def test_progress_line_classifies_rclone_output():
    lines = RCLONE_V.splitlines()
    assert up.progress_line(lines[1]) == ("copied", "B001/a.jpg")
    assert up.progress_line(lines[2])[0] == "problem" and "Rate Limit" in up.progress_line(lines[2])[1]
    assert up.progress_line(lines[3]) == ("stats", "878.906 KiB / 1.2 MiB, 70%, 434.461 KiB/s, ETA 1s")
    assert up.progress_line(lines[0])[0] == "other"


def test_logged_copy_reports_each_file_stats_and_problems(tmp_path):
    seen = []
    up.Rclone("wtb", binary=_fake_rclone(tmp_path)).copy_files(tmp_path, ["B001/a.jpg", "B002/b.jpg"], "F", log=seen.append)
    assert seen[0] == "  uploaded 1/2: B001/a.jpg" and seen[-1] == "  uploaded 2/2: B002/b.jpg"
    assert any("Rate Limit Exceeded" in s for s in seen) and any("70%" in s and "ETA" in s for s in seen)


def test_logged_copy_that_fails_raises_with_rclone_output(tmp_path):
    seen = []
    with pytest.raises(up.RcloneError, match="Rate Limit"):
        up.Rclone("wtb", binary=_fake_rclone(tmp_path, code=1)).copy_files(tmp_path, ["B001/a.jpg"], "F", log=seen.append)
    assert seen[0] == "  uploaded 1/1: B001/a.jpg"
