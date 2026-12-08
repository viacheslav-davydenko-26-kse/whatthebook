"""Batches and confirmation gates (M7): offline, no browser, scratch caches only."""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pytest
from openpyxl import load_workbook
from PIL import Image
from typer.testing import CliRunner

from whatthebook import cli_batch
from whatthebook.cli import app
from whatthebook.models import Book, Photo, PriceVerdict, ReviewDecision, SiteAttempt
from whatthebook.stages import batch as bt
from whatthebook.stages import review as rv
from whatthebook.stages.offers import STAGE_PREFIX, VERDICT_PREFIX, VERDICT_VERSION, VERSION, book_outcome
from whatthebook.store import Store

SITES = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]


def _book(i: int, status: str = "auto_flagged", **kw) -> Book:
    return Book(id=f"b{i}", photo_ids=[f"p{i}"], photo_names=[f"{i}.jpg"], author="A", title=f"T{i}",
                status=status, **kw)


def _photo(i: int, minute: int) -> Photo:
    return Photo(id=f"p{i}", path=f"{i}.jpg", name=f"{i}.jpg", taken_at=datetime(2026, 10, 22, 12, minute),
                 width=1, height=1, phash="0" * 16, norm_path=f"/nonexistent/{i}.jpg")


def _sheet(tmp_path, books, prefill):
    path = tmp_path / "review.xlsx"
    rv.export_review([(b, []) for b in books], path, prefill, ["help"])
    return path


def _set_action(path, row: int, action: str | None):
    wb = load_workbook(path)
    ws = wb[rv.SHEET]
    col = [c.value for c in ws[1]].index("action") + 1
    ws.cell(row, col, action)
    wb.save(path)


def test_gate_sheet_accept_on_auto_row_keeps_status_and_note(tmp_path):
    store = Store(tmp_path / "state.db")
    books = [_book(1), _book(2, status="auto"), _book(3, status="pending_review")]
    path = _sheet(tmp_path, books, {"b1": {"action": "accept"}, "b2": {"action": "accept"}})
    _set_action(path, 4, "exception")  # the uncertain row: the owner decides
    res = rv.import_gate_sheet(path, store, books)
    assert res.missing == [] and sorted(res.confirmed) == ["b1", "b2"]
    assert [d.book_id for d in res.stored] == ["b3"]
    assert store.get("b1", rv.STAGE, rv.VERSION, ReviewDecision) is None  # confirmation only: nothing cached
    after = {b.id: b for b in rv.apply_decisions(books, store)}
    assert after["b1"].status == "auto_flagged" and after["b3"].status == "exception"
    assert "видання не підтверджено" in book_outcome(after["b1"], [], SITES)["notes"]


def test_gate_sheet_with_an_empty_action_stores_nothing(tmp_path):
    store = Store(tmp_path / "state.db")
    books = [_book(1), _book(2, status="pending_review")]
    path = _sheet(tmp_path, books, {"b1": {"action": "override", "year": 1970}})
    res = rv.import_gate_sheet(path, store, books)
    assert res.missing == ["b2"] and not res.stored
    assert store.get("b1", rv.STAGE, rv.VERSION, ReviewDecision) is None


def test_gate_sheet_missing_row_counts_as_missing(tmp_path):
    store = Store(tmp_path / "state.db")
    path = _sheet(tmp_path, [_book(1)], {"b1": {"action": "accept"}})
    res = rv.import_gate_sheet(path, store, [_book(1), _book(2)])
    assert res.missing == ["b2 (no row in the sheet)"]


def test_earlier_decisions_come_back_and_are_not_rewritten(tmp_path):
    store = Store(tmp_path / "state.db")
    old = [ReviewDecision(book_id="b1", action="override", overrides={"year": 1961, "year_certain": False,
                                                                      "publisher": "Insel"},
                          photos=["1.jpg"], note="from the title page", decided_at=datetime(2026, 11, 26)),
           ReviewDecision(book_id="manual-x", action="exception", photos=["2.jpg"],
                          overrides={"author": "Eduard Mörike", "title": "Werke"}, note="stray volume",
                          decided_at=datetime(2026, 11, 26))]
    old[1].book_id = "manual-" + __import__("hashlib").sha256(b"2.jpg|Eduard M\xc3\xb6rike|Werke").hexdigest()[:8]
    for d in old:
        store.put(d.book_id, rv.STAGE, rv.VERSION, d)
    stamp = dict(store.db.execute("SELECT item_id, updated_at FROM results WHERE stage='review'").fetchall())
    books = rv.apply_decisions([_book(1), _book(2)], store)
    prefill = {b.id: rv.decision_prefill(d) for b in books
               if (d := store.get(b.id, rv.STAGE, rv.VERSION, ReviewDecision))}
    prefill["b2"] = {"action": "accept"}
    path = _sheet(tmp_path, books, prefill)
    res = rv.import_gate_sheet(path, store, books)
    assert res.missing == [] and not res.stored and len(res.unchanged) == 2 and res.confirmed == ["b2"]
    assert dict(store.db.execute("SELECT item_id, updated_at FROM results WHERE stage='review'").fetchall()) == stamp


def test_added_book_stays_in_the_batch_of_its_photo(tmp_path):
    store = Store(tmp_path / "state.db")
    d = ReviewDecision(book_id="manual-abc", action="exception", photos=["2.jpg"],
                       overrides={"author": "Eduard Mörike", "title": "Werke"}, decided_at=datetime(2026, 11, 26))
    store.put(d.book_id, rv.STAGE, rv.VERSION, d)
    assert "manual-abc" in {b.id for b in rv.apply_decisions([_book(1), _book(2)], store)}
    assert "manual-abc" not in {b.id for b in rv.apply_decisions([_book(3), _book(4)], store)}


def test_identify_gate_goes_stale_when_a_book_changes(tmp_path):
    store = Store(tmp_path / "state.db")
    books = [_book(1), _book(2)]
    fp = bt.identify_fingerprint(books)
    assert bt.gate_state(store, "x", "identify", fp) == "pending"
    with pytest.raises(bt.GateError, match="not confirmed"):
        bt.require(store, "x", "identify", fp, "wtb confirm identify x")
    bt.record_gate(store, "x", "identify", fp, {})
    assert bt.gate_state(store, "x", "identify", fp) == "done"
    books[1].year = 1999
    fp2 = bt.identify_fingerprint(books)
    assert bt.gate_state(store, "x", "identify", fp2) == "stale"
    with pytest.raises(bt.GateError, match="changed since"):
        bt.require(store, "x", "identify", fp2, "wtb confirm identify x")


def test_capture_gate_goes_stale_when_a_price_or_verdict_changes(tmp_path):
    store = Store(tmp_path / "state.db")
    shot = tmp_path / "s.jpg"
    shot.write_bytes(b"jpeg")
    b = _book(1, status="auto")
    a = SiteAttempt(book_id="b1", site="abebooks", status="ok", price="5.00", currency="USD", url="u",
                    screenshot=str(shot))
    store.put("b1", STAGE_PREFIX + "abebooks", VERSION, a)
    fp = bt.capture_fingerprint(store, [b], SITES, 3)
    store.put("b1", VERDICT_PREFIX + "abebooks", VERDICT_VERSION,
              PriceVerdict(book_id="b1", site="abebooks", verdict="✓", price="5.00", currency="USD", url="u",
                           decided_at=datetime(2026, 11, 27)))
    fp_v = bt.capture_fingerprint(store, [b], SITES, 3)
    assert fp_v != fp
    shot.write_bytes(b"other bytes")  # a recapture with the same name
    assert bt.capture_fingerprint(store, [b], SITES, 3) != fp_v


def test_ids_are_assigned_once_and_appended(tmp_path):
    store = Store(tmp_path / "state.db")
    bt.register(store, "x", tmp_path)
    reg = bt.assign_ids(store, "x", [_photo(2, 5), _photo(1, 9)], [_book(1), _book(2)])
    assert reg["photos"]["p2"]["id"] == "P001" and reg["photos"]["p1"]["id"] == "P002"  # by time taken
    assert reg["books"] == {"b1": "B001", "b2": "B002"}
    reg = bt.assign_ids(store, "x", [_photo(3, 1), _photo(2, 5), _photo(1, 9)], [_book(3), _book(1), _book(2)])
    assert reg["photos"]["p3"]["id"] == "P003" and reg["photos"]["p2"]["id"] == "P001"  # no renumbering
    assert reg["books"]["b3"] == "B003" and reg["books"]["b1"] == "B001"


def test_batch_name_is_checked():
    assert bt.check_name("kse-shelf_1.a") == "kse-shelf_1.a"
    for bad in ("", "../x", "a b", "-x"):
        with pytest.raises(ValueError):
            bt.check_name(bad)


@pytest.fixture
def batch_env(tmp_path, monkeypatch):
    """A scratch work/ and batches/ with one batch of 2 synthetic photos, and resolve faked (no Lens)."""
    monkeypatch.setenv("WTB_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("WTB_BATCHES_DIR", str(tmp_path / "batches"))
    folder = tmp_path / "batches" / "b1" / "photos"
    folder.mkdir(parents=True)
    for i in range(2):
        Image.fromarray(np.full((20, 30, 3), i * 90, dtype=np.uint8)).save(folder / f"{i}.jpg")
    books = [_book(1), _book(2, status="pending_review")]
    store = Store(tmp_path / "work" / "state.db")
    bt.register(store, "b1", folder)
    bt.save_books(store, "b1", books)

    def fake_resolve(src, offline):
        import whatthebook.config as config_mod
        cfg = config_mod.load()
        s = Store(cfg.work_dir / "state.db")
        return cfg, s, [(b, []) for b in rv.apply_decisions(books, s)], []

    monkeypatch.setattr(cli_batch, "_resolve_all_photos", fake_resolve)
    monkeypatch.setattr(cli_batch, "_write_books_report", lambda pairs, out: {})
    return tmp_path, store, books


def test_capture_refuses_without_gate(batch_env):
    r = CliRunner().invoke(app, ["capture", "b1"])
    assert r.exit_code == 1 and "not confirmed yet" in r.output


def test_confirm_identify_records_the_gate_only_on_yes(batch_env):
    tmp_path, store, books = batch_env
    sheet = tmp_path / "batches" / "b1" / "1-identify" / "review.xlsx"
    rv.export_review([(b, []) for b in books], sheet, {"b1": {"action": "accept"}})
    r = CliRunner().invoke(app, ["confirm", "identify", "b1"], input="y\n")
    assert r.exit_code == 1 and "1 rows have no action" in r.output  # b2 still undecided
    _set_action(sheet, 3, "reject")
    r = CliRunner().invoke(app, ["confirm", "identify", "b1"], input="n\n")
    assert r.exit_code == 1 and "nothing recorded" in r.output
    assert bt.gate(store, "b1", "identify") is None and not bt.registry(store, "b1")["photos"]
    r = CliRunner().invoke(app, ["confirm", "identify", "b1"], input="y\n")
    assert r.exit_code == 0, r.output
    g = bt.gate(store, "b1", "identify")
    assert g["counts"]["priced"] == 1 and g["counts"]["rejected"] == 1
    reg = bt.registry(store, "b1")
    assert sorted(v["id"] for v in reg["photos"].values()) == ["P001", "P002"]
    r = CliRunner().invoke(app, ["status", "b1"])
    assert "identify  done" in r.output and "next: wtb capture b1" in r.output
