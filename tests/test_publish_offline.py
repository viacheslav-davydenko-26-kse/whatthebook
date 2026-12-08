"""Online publish into a Drive folder per batch: offline, synthetic batch, fake rclone tree, scratch caches."""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pytest
from openpyxl import load_workbook
from PIL import Image
from typer.testing import CliRunner

from whatthebook import config as config_mod
from whatthebook.cli import app
from whatthebook.models import Book, SiteAttempt
from whatthebook.stages import batch as bt
from whatthebook.stages import publish as pb
from whatthebook.stages import report as rp
from whatthebook.stages import upload as up
from whatthebook.stages.offers import STAGE_PREFIX, VERSION
from whatthebook.store import Store

SITES = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]
DAY = "2026-11-27"
F = f"shelf_{DAY}"  # the Drive folder: config [publish] folder = "{report}"
ABE, AMZ = "screenshots/B001_First_Book-abebooks.jpg", "screenshots/B001_First_Book-amazon.jpg"
EXC = "exception_photos/B002_P003.jpg"  # b2 (an exception) has no screenshot: its photo goes online too


class TreeDrive(up.Rclone):
    """In-memory Drive tree under the remote root, with rclone's lsjson shape (Name, Path, ID, Hashes)."""

    def __init__(self):
        super().__init__("wtb")
        self.dirs: dict[str, str] = {}
        self.files: dict[str, dict] = {}
        self.links: list[str] = []
        self.fail_link: set[str] = set()
        self.n = 0

    def _id(self):
        self.n += 1
        return f"FILEID{self.n:06d}xyz"

    def _mk(self, path: str):
        parts = path.split("/")
        for k in range(1, len(parts) + 1):
            self.dirs.setdefault("/".join(parts[:k]), self._id())

    def lsjson(self, *parts, dirs_only=False, recursive=False):
        prefix = "/".join(parts)
        if dirs_only:
            return [{"Name": d, "Path": d, "ID": i, "IsDir": True} for d, i in self.dirs.items()
                    if "/" not in d and not prefix]
        if prefix and prefix not in self.dirs:
            raise up.RcloneError(f"directory not found: {prefix}")
        out = []
        for p, e in self.files.items():
            if not p.startswith(prefix + "/"):
                continue
            rel = p[len(prefix) + 1:]
            if recursive or "/" not in rel:
                out.append({**e, "Name": rel.rsplit("/", 1)[-1], "Path": rel})
        return out

    def mkdir(self, *parts):
        self._mk("/".join(parts))

    def _put(self, src: Path, path: str):
        self._mk(path.rsplit("/", 1)[0])
        old = self.files.get(path)
        self.files[path] = {"ID": old["ID"] if old else self._id(), "Hashes": {"sha256": up.sha256(src)}}

    def copy_files(self, src_dir, names, *dst, log=None):
        for n in names:
            self._put(Path(src_dir) / n, "/".join(dst) + "/" + n)

    def copyto(self, src, *dst):
        self._put(Path(src), "/".join(dst))

    def link(self, *parts):
        path = "/".join(parts)
        if path in self.fail_link:
            raise up.RcloneError("rate limited")
        self.links.append(path)
        return "https://drive.google.com/open?id=x"

    def permissions(self, *parts):
        return [{"type": "anyone", "role": "reader"}] if "/".join(parts) in self.links else []

    def dir_permissions(self, name):
        return [{"type": "anyone", "role": "reader"}] if name in self.links else []


def _jpg(path, shade):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.full((40, 60, 3), shade, dtype=np.uint8)).save(path)
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Batch `shelf`: b1 with 2 prices (distinct screenshots), b2 an exception; the report is built and
    confirmed. Drive is a fake tree."""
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
    for site, price, cur, shade in [("abebooks", "5.00", "USD", 200), ("amazon", "7.50", "GBP", 150)]:
        shot = _jpg(tmp_path / "output" / "screens" / f"First_Book-{site}.jpg", shade)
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
    bt.record_gate(store, "shelf", "identify", bt.identify_fingerprint(books), {})
    bt.record_gate(store, "shelf", "capture", bt.capture_fingerprint(store, books, SITES, 3), {})
    drive = TreeDrive()
    monkeypatch.setattr(up, "Rclone", lambda *a, **k: drive)
    opened = []
    monkeypatch.setattr(up, "check_public", lambda url, timeout=30: (opened.append(url) or True, "HTTP 200"))
    return tmp_path, store, books, drive, opened


def _report(env, confirm=True):
    tmp_path, store, books, *_ = env
    folder = rp.build(store, tmp_path / "batches" / "shelf" / "3-report", "shelf", books, SITES, 3, "test", day=DAY)
    if confirm:
        bt.record_gate(store, "shelf", "report", rp.source_fingerprint(store, "shelf", books, SITES, 3), {})
    return folder


def _publish(input_=None):
    return CliRunner().invoke(app, ["publish", "shelf"], input=input_)


def _status():
    return CliRunner().invoke(app, ["status", "shelf"]).output


def test_publish_refuses_without_report_gate(env):
    _report(env, confirm=False)
    r = _publish()
    assert r.exit_code == 1 and "gate 'report'" in r.output


def test_publish_creates_the_batch_folder_with_screenshots_and_workbook(env):
    tmp_path, store, books, drive, opened = env
    folder = _report(env)
    r = _publish("y\ny\n")
    assert r.exit_code == 0, r.output
    assert [d for d in drive.dirs if "/" not in d] == [F]  # one folder in the root, named after the report
    assert set(drive.files) == {f"{F}/{ABE}", f"{F}/{AMZ}", f"{F}/{EXC}", f"{F}/table-online.xlsx"}
    assert drive.files[f"{F}/{EXC}"]["Hashes"]["sha256"] == rp.sha256(folder / EXC)
    online = folder / pb.ONLINE_NAME
    wb = load_workbook(online)
    ws = wb["Каталог"]
    assert ws["E2"].hyperlink.target == f"https://drive.google.com/file/d/{drive.files[f'{F}/' + ABE]['ID']}/view"
    assert ws["F2"].hyperlink.target == f"https://drive.google.com/file/d/{drive.files[f'{F}/' + AMZ]['ID']}/view"
    assert wb["винятки"]["K2"].hyperlink.target == \
        f"https://drive.google.com/file/d/{drive.files[f'{F}/' + EXC]['ID']}/view"
    assert pb.diff_tables(folder / "table.xlsx", online) == []
    meta = {r[0].value: r[1].value for r in wb["meta"].iter_rows()}
    assert f"{F}/screenshots" in meta["посилання"]
    assert drive.files[f"{F}/table-online.xlsx"]["Hashes"]["sha256"] == rp.sha256(online)
    # one sharing call: the batch folder (everything in it inherits it); the root is not touched
    assert drive.links == [F]
    assert "folder " + F + ": anyone-with-link permission: True" in r.output
    assert sorted(opened) == sorted([ws["E2"].hyperlink.target, ws["F2"].hyperlink.target,
                                     wb["винятки"]["K2"].hyperlink.target])
    # stage 7 (the M5 screenshots folder) is not used
    assert store.get(rp.sha256(folder / ABE), up.STAGE, up.VERSION, up.DriveFile) is None
    assert rp.check_report(folder, store, SITES, 3)[0] == []
    with zipfile.ZipFile(folder.with_name(folder.name + ".zip")) as z:
        assert z.read(f"{folder.name}/{pb.ONLINE_NAME}") == online.read_bytes()
    rec = pb.last(store, "shelf")
    assert rec["layout"] == "batch-folder" and rec["drive_folder"] == F and rec["sharing"] == "folder"
    assert rec["drive_folder_id"] == drive.dirs[F] and rec["drive_id"] == drive.files[f"{F}/table-online.xlsx"]["ID"]
    assert "publish      done" in _status()
    plog = (tmp_path / "batches" / "shelf" / "logs" / "publish.log").read_text()
    assert plog.startswith("\n===== ") and "uploading 2 screenshots" in plog and "uploading 1 exception photos" in plog  # header: date + argv
    assert "asked: Publish to Drive" in plog and plog.count("answer: yes") == 2 and "published: " in plog


def test_rerun_uploads_nothing_and_asks_nothing(env):
    tmp_path, store, books, drive, opened = env
    _report(env)
    assert _publish("y\ny\n").exit_code == 0
    before = {k: dict(v) for k, v in drive.files.items()}
    r = _publish()  # no input: a question would abort
    assert r.exit_code == 0, r.output
    assert "3 already there, 0 to upload" in r.output and "already on Drive" in r.output
    assert drive.files == before


def test_no_to_the_drive_question_changes_nothing(env):
    tmp_path, store, books, drive, opened = env
    _report(env)
    r = _publish("n\n")
    assert r.exit_code == 1 and "nothing uploaded or shared" in r.output
    assert drive.files == {} and drive.dirs == {} and pb.last(store, "shelf") is None


def test_no_to_the_workbook_keeps_it_local(env):
    tmp_path, store, books, drive, opened = env
    folder = _report(env)
    r = _publish("y\nn\n")
    assert r.exit_code == 1 and "nothing recorded" in r.output
    assert f"{F}/table-online.xlsx" not in drive.files and len(drive.files) == 3
    assert pb.last(store, "shelf") is None and (folder / pb.ONLINE_NAME).is_file()
    assert rp.check_report(folder, store, SITES, 3)[0] == []
    assert "publish      pending" in _status()
    r = _publish("y\n")  # only the workbook question is left
    assert r.exit_code == 0, r.output
    assert "publish      done" in _status()


def test_never_overwrites_another_file_at_the_same_path(env, tmp_path):
    _, store, books, drive, _ = env
    folder = _report(env)
    other = tmp_path / "other.jpg"
    other.write_bytes(b"someone else's file")
    drive._put(other, f"{F}/{AMZ}")
    keep = dict(drive.files[f"{F}/{AMZ}"])
    r = _publish("y\ny\n")
    assert r.exit_code == 0, r.output
    assert drive.files[f"{F}/{AMZ}"] == keep
    variant = f"{F}/screenshots/B001_First_Book-amazon-{rp.sha256(folder / AMZ)[:8]}.jpg"
    link = load_workbook(folder / pb.ONLINE_NAME)["Каталог"]["F2"].hyperlink.target
    assert link == f"https://drive.google.com/file/d/{drive.files[variant]['ID']}/view"


def test_a_failed_folder_share_resumes_without_uploading_again(env):
    tmp_path, store, books, drive, opened = env
    _report(env)
    drive.fail_link = {F}
    r = _publish("y\n")
    assert r.exit_code == 1 and "sharing the folder failed" in r.output and pb.last(store, "shelf") is None
    ids = {k: v["ID"] for k, v in drive.files.items()}
    drive.fail_link = set()
    r = _publish("y\ny\n")
    assert r.exit_code == 0, r.output
    assert "3 already there, 0 to upload" in r.output and "share the folder" in r.output
    assert {k: v["ID"] for k, v in drive.files.items() if k in ids} == ids
    assert drive.links == [F]


@pytest.fixture
def files_mode(monkeypatch):
    orig = config_mod.Config.section
    monkeypatch.setattr(config_mod.Config, "section", lambda self, name: (
        {**orig(self, name), "share": "files"} if name == "publish" else orig(self, name)))


def test_files_mode_shares_each_screenshot_and_resumes(env, files_mode):
    tmp_path, store, books, drive, opened = env
    _report(env)
    drive.fail_link = {f"{F}/{AMZ}"}
    r = _publish("y\n")
    assert r.exit_code == 1 and "sharing failed" in r.output
    drive.fail_link = set()
    r = _publish("y\ny\n")
    assert r.exit_code == 0, r.output
    assert "give 1 files" in r.output
    assert sorted(drive.links) == sorted([f"{F}/{ABE}", f"{F}/{AMZ}", f"{F}/{EXC}"])  # the folder and the workbook are not shared
    assert pb.last(store, "shelf")["sharing"] == "files"


def test_checks_catch_a_wrong_link_any_other_difference_and_a_listing_mismatch(env):
    tmp_path, store, books, drive, opened = env
    folder = _report(env)
    assert _publish("y\ny\n").exit_code == 0
    placed = {k: pb.Remote(**v) for k, v in pb.drive_state(store, "shelf")["files"].items()}
    online = folder / pb.ONLINE_NAME
    wb = load_workbook(online)
    ws = wb["Каталог"]
    ws["E2"].hyperlink, ws["C2"] = ws["F2"].hyperlink.target, 1991  # E2 opens F2's screenshot; year changed
    wb["винятки"]["K2"].hyperlink = ws["F2"].hyperlink.target  # the exception's photo link opens a screenshot
    wb.save(online)
    text = "\n".join(pb.check_online(folder, pb.manifest(folder), placed)[0])
    assert "Каталог!E2 (b1): link" in text and "Каталог!C2: (1990" in text
    assert "винятки!K2 (b2): photo link" in text
    assert any("sha256 differs" in p for p in rp.check_report(folder, store, SITES, 3)[0])
    drive.files[f"{F}/{AMZ}"]["Hashes"] = {"sha256": "0" * 64}  # Drive no longer holds those bytes
    assert pb.check_listing(drive, F, placed) == [
        f"{AMZ}: Drive sha256 000000000000 != {placed[AMZ].sha256[:12]}"]


def test_rebuilt_report_makes_publish_stale(env):
    tmp_path, store, books, drive, opened = env
    _report(env)
    assert _publish("y\ny\n").exit_code == 0
    _report(env)  # rebuilt: table-online.xlsx is gone until the next publish
    assert "publish      stale" in _status()
    r = _publish("y\n")  # screenshots are all there; a new workbook (asked unless its bytes are on Drive)
    assert r.exit_code == 0, r.output
    assert "publish      done" in _status()


def test_folder_name():
    assert pb.folder_name("shelf", "{report}", "shelf_2026-11-27") == "shelf_2026-11-27"
    assert pb.folder_name("shelf", "{batch}", "shelf_2026-11-27") == "shelf"
    assert pb.folder_name("shelf", "WhatTheBook {batch} {date}", "shelf_2026-11-27") == "WhatTheBook shelf 2026-11-27"
    for bad in ("{batch}/x", ".hidden", ""):
        with pytest.raises(ValueError):
            pb.folder_name("shelf", bad, "shelf_2026-11-27")
