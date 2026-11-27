"""Online publish (M9): offline, synthetic batch, fake rclone Drive, scratch caches only."""

from __future__ import annotations

import zipfile

import numpy as np
import pytest
from openpyxl import load_workbook
from PIL import Image
from typer.testing import CliRunner

from test_upload_export_offline import FakeDrive
from whatthebook.cli import app
from whatthebook.models import Book, SiteAttempt
from whatthebook.stages import batch as bt
from whatthebook.stages import export as ex
from whatthebook.stages import publish as pb
from whatthebook.stages import report as rp
from whatthebook.stages import upload as up
from whatthebook.stages.offers import STAGE_PREFIX, VERSION
from whatthebook.store import Store

SITES = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]
DAY = "2026-11-27"


def _jpg(path, shade):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.full((40, 60, 3), shade, dtype=np.uint8)).save(path)
    return path


class Drive(FakeDrive):
    def permissions(self, *parts):
        return [{"type": "anyone", "role": "reader"}]


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Batch `shelf`: b1 with 2 prices (distinct screenshots), b2 an exception; report built and confirmed;
    the owner's M5 consent for uploading and sharing is cached."""
    monkeypatch.setenv("WTB_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("WTB_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("WTB_REPORTS_DIR", str(tmp_path / "reports"))
    folder = tmp_path / "inbox" / "shelf"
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
    for key in ("drive-upload", "drive-share"):
        store.put_json(key, up.CONSENT_STAGE, 1, {"approved_at": "2026-11-27T09:00:00+00:00", "question": "?"})
    drive = Drive()
    monkeypatch.setattr(up, "Rclone", lambda *a, **k: drive)
    opened = []
    monkeypatch.setattr(up, "check_public", lambda url, timeout=30: (opened.append(url) or True, "HTTP 200"))
    return tmp_path, store, books, drive, opened


def _report(env, confirm=True):
    tmp_path, store, books, *_ = env
    folder = rp.build(store, tmp_path / "reports", "shelf", books, SITES, 3, "test", day=DAY)
    if confirm:
        bt.record_gate(store, "shelf", "report", rp.source_fingerprint(store, "shelf", books, SITES, 3), {})
    return folder


def _publish(input_=None):
    return CliRunner().invoke(app, ["publish", "shelf"], input=input_)


def test_publish_refuses_without_report_gate(env):
    _report(env, confirm=False)
    r = _publish()
    assert r.exit_code == 1 and "gate 'report'" in r.output


def test_publish_uploads_checks_and_records(env):
    tmp_path, store, books, drive, opened = env
    folder = _report(env)
    r = _publish("y\n")
    assert r.exit_code == 0, r.output
    shots = drive.files["WhatTheBook screenshots " + DAY]
    online = folder / pb.ONLINE_NAME
    wb = load_workbook(online)
    links = {wb["Каталог"]["E2"].hyperlink.target, wb["Каталог"]["F2"].hyperlink.target}
    assert links == {f"https://drive.google.com/file/d/{shots[n]['ID']}/view"
                     for n in ("First_Book-abebooks.jpg", "First_Book-amazon.jpg")}
    assert pb.diff_tables(folder / "table.xlsx", online) == []
    meta = {r[0].value: r[1].value for r in wb["meta"].iter_rows()}
    assert "Google Drive" in meta["посилання"] and DAY in meta["посилання"]
    # the workbook is next to the screenshots, with the sha256 read back
    name = f"shelf_{DAY}_{pb.ONLINE_NAME}"
    assert shots[name]["Hashes"]["sha256"] == rp.sha256(online)
    assert not any(name in l for l in drive.links)  # its sharing is not changed
    assert sorted(opened) == sorted(links)
    # the folder still passes its check, and the zip holds the same file
    assert rp.check_report(folder, store, SITES, 3)[0] == []
    with zipfile.ZipFile(folder.with_name(folder.name + ".zip")) as z:
        assert z.read(f"{folder.name}/{pb.ONLINE_NAME}") == online.read_bytes()
    rec = pb.last(store, "shelf")
    assert rec["drive_id"] == shots[name]["ID"] and rec["price_links"] == 2 and rec["uploaded"]
    out = CliRunner().invoke(app, ["status", "shelf"]).output
    assert "publish      done" in out and "published" in out


def test_rerun_uploads_nothing_and_does_not_ask(env):
    tmp_path, store, books, drive, opened = env
    _report(env)
    assert _publish("y\n").exit_code == 0
    n_files = sum(len(v) for v in drive.files.values())
    r = _publish()  # no input: a question would abort
    assert r.exit_code == 0, r.output
    assert "already on Drive" in r.output and "0 to upload" in r.output
    assert sum(len(v) for v in drive.files.values()) == n_files


def test_no_answer_uploads_no_workbook(env):
    tmp_path, store, books, drive, opened = env
    folder = _report(env)
    r = _publish("n\n")
    assert r.exit_code == 1 and "nothing recorded" in r.output
    assert not any(n.endswith(pb.ONLINE_NAME) for v in drive.files.values() for n in v)
    assert pb.last(store, "shelf") is None
    assert (folder / pb.ONLINE_NAME).is_file()  # ready locally, listed in the manifest
    assert rp.check_report(folder, store, SITES, 3)[0] == []
    assert "publish      pending" in CliRunner().invoke(app, ["status", "shelf"]).output


def test_checks_catch_a_wrong_link_and_any_other_difference(env):
    tmp_path, store, books, drive, opened = env
    folder = _report(env)
    assert _publish("y\n").exit_code == 0
    online = folder / pb.ONLINE_NAME
    wb = load_workbook(online)
    ws = wb["Каталог"]
    ws["E2"].hyperlink, ws["C2"] = ws["F2"].hyperlink.target, 1991  # E2 opens F2's screenshot; year changed
    wb.save(online)
    problems, _ = pb.check_online(folder, pb.manifest(folder), store)
    text = "\n".join(problems)
    assert "Каталог!E2 (b1): link" in text and "Каталог!C2: (1990" in text
    assert any("sha256 differs" in p for p in rp.check_report(folder, store, SITES, 3)[0])


def test_listing_check_and_never_overwrite(env, tmp_path):
    _, store, books, drive, _ = env
    folder = _report(env)
    assert _publish("y\n").exit_code == 0
    dname = "WhatTheBook screenshots " + DAY
    entry = drive.files[dname]["First_Book-amazon.jpg"]
    entry["Hashes"] = {"sha256": "0" * 64}  # Drive no longer holds those bytes
    d = store.get(rp.sha256(folder / "screenshots/B001/First_Book-amazon.jpg"), up.STAGE, up.VERSION, up.DriveFile)
    assert pb.check_listing(drive, dname, [d]) == [f"First_Book-amazon.jpg: Drive sha256 000000000000 != cached "
                                                  f"{d.screenshot_sha256[:12]}"]
    other = tmp_path / "x.xlsx"
    other.write_bytes(b"other bytes")
    name, existing = pb.remote_workbook(drive, dname, other, f"shelf_{DAY}_{pb.ONLINE_NAME}")
    assert existing is None and name == f"shelf_{DAY}_table-online-{rp.sha256(other)[:8]}.xlsx"


def test_rebuilt_report_makes_publish_stale(env):
    tmp_path, store, books, drive, opened = env
    _report(env)
    assert _publish("y\n").exit_code == 0
    _report(env)  # the same content rebuilt: table-online.xlsx is gone until the next publish
    assert "publish      stale" in CliRunner().invoke(app, ["status", "shelf"]).output
    r = _publish("y\n")  # a new table-online.xlsx (asked again unless its bytes are already on Drive)
    assert r.exit_code == 0, r.output
    assert "publish      done" in CliRunner().invoke(app, ["status", "shelf"]).output
