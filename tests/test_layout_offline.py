"""Batch folder layout (layout.py): every file of a batch is under batches/<batch>/, and `wtb batch migrate`
moves the pre-2026-12-08 layout there without making a gate stale."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image
from typer.testing import CliRunner

import whatthebook.cli as cli
from whatthebook import cli_batch
from whatthebook import config as config_mod
from whatthebook.cli import app
from whatthebook.layout import batch_paths
from whatthebook.models import Book, Photo, SiteAttempt
from whatthebook.stages import batch as bt
from whatthebook.stages import ingest as ingest_stage
from whatthebook.stages.offers import STAGE_PREFIX, VERSION
from whatthebook.store import Store

SITES = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]


def _jpg(path, shade):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.full((20, 30, 3), shade, dtype=np.uint8)).save(path)
    return path


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WTB_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("WTB_BATCHES_DIR", str(tmp_path / "batches"))
    monkeypatch.setattr(config_mod.Config, "legacy_inbox_dir", property(lambda self: tmp_path / "inbox"))
    monkeypatch.setattr(config_mod.Config, "legacy_reports_dir", property(lambda self: tmp_path / "reports"))
    monkeypatch.setattr(cli_batch, "_other_wtb_runs", lambda: [])
    return tmp_path, Store(tmp_path / "work" / "state.db")


def test_capture_writes_only_into_the_batch_folder(scratch, monkeypatch):
    tmp_path, store = scratch
    folder = tmp_path / "batches" / "b1" / "photos"
    _jpg(folder / "0.jpg", 10)
    books = [Book(id="b1", photo_ids=["p1"], photo_names=["0.jpg"], author="A", title="T", status="auto")]
    bt.register(store, "b1", folder)
    bt.save_books(store, "b1", books)
    bt.record_gate(store, "b1", "identify", bt.identify_fingerprint(books), {})
    seen = {}

    def fake_parallel(books, store, sites, slugs, dirs, profile, **kw):
        seen["dirs"] = dirs
        shot = dirs["screens"] / "T-AbeBooks-1.jpg"
        _jpg(shot, 200)
        store.put("b1", STAGE_PREFIX + "abebooks", VERSION,
                  SiteAttempt(book_id="b1", site="abebooks", status="ok", price="1.00", currency="USD",
                              screenshot=str(shot), visible_price="US$ 1.00"))

    import whatthebook.stages.parallel as par
    monkeypatch.setattr(par, "run_parallel", fake_parallel)
    monkeypatch.setattr(cli_batch, "_proof_build", lambda cfg, store, books, path: seen.setdefault("proof", path) and 0)
    r = CliRunner().invoke(app, ["capture", "b1", "--sites", "abebooks"])
    assert r.exit_code == 0, r.output
    bp = batch_paths(config_mod.load(), "b1")
    assert seen["dirs"]["screens"] == bp.screens and seen["dirs"]["rejected"] == bp.rejected
    assert seen["proof"] == bp.proof_sheet == tmp_path / "batches" / "b1" / "2-capture" / "proof.xlsx"
    for f in ("2-capture/attempts.csv", "2-capture/summary.json", "index.html", "README.md", "logs/offers.log",
              "2-capture/screens/T-AbeBooks-1.jpg"):
        assert (bp.root / f).is_file(), f
    assert not (tmp_path / "output" / "offers").exists() and not (tmp_path / "output" / "index.html").exists()
    assert "1-identify/review.xlsx" in bp.readme.read_text()


def _legacy(tmp_path, store):
    """Batch `shelf` in the old layout: photos in inbox/, gate sheet in work/batches/, screenshots, proof
    sheet and crops in output/offers/, the report in reports/; both gates confirmed."""
    photos = [_jpg(tmp_path / "inbox" / "shelf" / f"{n}.jpg", 40 * n) for n in range(2)]
    ids = [bt.file_id(p) for p in photos]
    for p, pid in zip(photos, ids):
        store.put(pid, ingest_stage.STAGE, ingest_stage.VERSION,
                  Photo(id=pid, path=str(p), name=p.name, width=1, height=1, phash="0" * 16, norm_path="/x.jpg"))
    books = [Book(id="b1", photo_ids=ids[:1], photo_names=["0.jpg"], author="A", title="T", status="auto"),
             Book(id="b2", photo_ids=ids[1:], photo_names=["1.jpg"], author="B", title="U", status="auto")]
    (tmp_path / "work" / "batches" / "shelf" / "review_thumbs").mkdir(parents=True)
    (tmp_path / "work" / "batches" / "shelf" / "review.xlsx").write_bytes(b"gate")
    off = tmp_path / "output" / "offers"
    ok = _jpg(off / "screens" / "T-AbeBooks-1.jpg", 200)
    bad = _jpg(off / "rejected" / "T-Amazon-error.jpg", 100)
    _jpg(off / "proof" / "T-AbeBooks-1_page.jpg", 50)
    other = _jpg(off / "screens" / "Other-AbeBooks-1.jpg", 120)  # a book of no batch: stays
    store.put("b1", STAGE_PREFIX + "abebooks", VERSION,
              SiteAttempt(book_id="b1", site="abebooks", status="ok", price="1.00", currency="USD",
                          screenshot="output/offers/screens/T-AbeBooks-1.jpg", visible_price="US$ 1.00"))
    store.put("b1", STAGE_PREFIX + "amazon", VERSION,
              SiteAttempt(book_id="b1", site="amazon", status="error", failed_screenshots=[str(bad)]),
              status="error")
    store.put("zz", STAGE_PREFIX + "abebooks", VERSION,
              SiteAttempt(book_id="zz", site="abebooks", status="ok", price="2.00", screenshot=str(other)))
    (off / "proof-shelf.xlsx").write_bytes(b"proof")
    (tmp_path / "reports" / "shelf_2026-11-30").mkdir(parents=True)
    (tmp_path / "reports" / "shelf_2026-11-30.zip").write_bytes(b"zip")
    bt.register(store, "shelf", tmp_path / "inbox" / "shelf")
    bt.save_books(store, "shelf", books)
    bt.record_gate(store, "shelf", "identify", bt.identify_fingerprint(books), {})
    bt.record_gate(store, "shelf", "capture", bt.capture_fingerprint(store, books, SITES, 3), {})
    return books, ok, other


def test_migrate_moves_the_old_layout_and_keeps_the_gates(scratch):
    tmp_path, store = scratch
    books, ok, other = _legacy(tmp_path, store)
    r = CliRunner().invoke(app, ["batch", "migrate", "--dry-run"])
    assert r.exit_code == 0, r.output
    assert ok.is_file() and "screenshot 2" in r.output and "photo 2" in r.output
    r = CliRunner().invoke(app, ["batch", "migrate"])
    assert r.exit_code == 0, r.output
    store = Store(tmp_path / "work" / "state.db")
    b = tmp_path / "batches" / "shelf"
    for f in ("photos/0.jpg", "photos/1.jpg", "1-identify/review.xlsx", "1-identify/books.csv",
              "2-capture/proof.xlsx", "2-capture/screens/T-AbeBooks-1.jpg", "2-capture/rejected/T-Amazon-error.jpg",
              "2-capture/proof/T-AbeBooks-1_page.jpg", "3-report/shelf_2026-11-30.zip", "README.md", "index.html"):
        assert (b / f).exists(), f
    assert (b / "1-identify" / "review_thumbs").is_dir() and (b / "3-report" / "shelf_2026-11-30").is_dir()
    assert not (tmp_path / "inbox").exists() and not (tmp_path / "work" / "batches").exists()
    assert not (tmp_path / "reports").exists() and not ok.exists() and other.is_file()
    a = store.get_any("b1", STAGE_PREFIX + "abebooks", VERSION, SiteAttempt)
    assert a.screenshot == str(b / "2-capture" / "screens" / "T-AbeBooks-1.jpg")
    e = store.get_any("b1", STAGE_PREFIX + "amazon", VERSION, SiteAttempt)
    assert e.failed_screenshots == [str(b / "2-capture" / "rejected" / "T-Amazon-error.jpg")] and e.status == "error"
    assert store.get_any("zz", STAGE_PREFIX + "abebooks", VERSION, SiteAttempt).screenshot == str(other)
    ph = store.get(books[0].photo_ids[0], ingest_stage.STAGE, ingest_stage.VERSION, Photo)
    assert ph.path == str(b / "photos" / "0.jpg")
    assert bt.registry(store, "shelf")["folder"] == str(b / "photos")
    assert bt.gate_state(store, "shelf", "capture", bt.capture_fingerprint(store, books, SITES, 3)) == "done"
    assert list((tmp_path / "work").glob("state.db.bak-*-before-batch-layout"))
    r = CliRunner().invoke(app, ["batch", "migrate"])  # a second run changes nothing
    assert r.exit_code == 0 and "nothing to migrate" in r.output


def test_migrate_refuses_while_another_wtb_runs(scratch, monkeypatch):
    tmp_path, store = scratch
    _, ok, _ = _legacy(tmp_path, store)
    monkeypatch.setattr(cli_batch, "_other_wtb_runs", lambda: ["123: wtb capture shelf"])
    r = CliRunner().invoke(app, ["batch", "migrate"])
    assert r.exit_code == 1 and "another wtb command is running" in r.output and ok.is_file()


def test_old_layout_batch_asks_for_migrate(scratch):
    tmp_path, store = scratch
    _jpg(tmp_path / "inbox" / "old" / "0.jpg", 10)
    r = CliRunner().invoke(app, ["identify", "old", "--offline"])
    assert r.exit_code != 0 and "wtb batch migrate" in r.output


def test_moved_photo_path_follows_on_ingest(scratch):
    tmp_path, store = scratch
    p = _jpg(tmp_path / "a" / "0.jpg", 10)
    cfg = config_mod.load()
    ph = ingest_stage.ingest_photo(p, cfg, store)
    q = tmp_path / "b" / "0.jpg"
    q.parent.mkdir()
    p.rename(q)
    assert ingest_stage.ingest_photo(q, cfg, store).path == str(q)
    assert store.get(ph.id, ingest_stage.STAGE, ingest_stage.VERSION, Photo).path == str(q)


def test_offers_on_a_batch_book_captures_into_its_batch(scratch, monkeypatch):
    tmp_path, store = scratch
    books = [Book(id="b1", photo_ids=["p1"], photo_names=["0.jpg"], author="A", title="T", status="auto")]
    bt.register(store, "b1", tmp_path / "batches" / "b1" / "photos")
    bt.save_books(store, "b1", books)
    seen = []
    monkeypatch.setattr(cli, "_run_offers", lambda cfg, store, books, sites, redo, seq, bp=None: seen.append(bp))
    r = CliRunner().invoke(app, ["offers", "--book", "b1"])
    assert r.exit_code == 0, r.output
    assert seen and seen[0].root == tmp_path / "batches" / "b1"
