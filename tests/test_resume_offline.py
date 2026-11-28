"""Store and resume (M6): a run killed mid-stage resumes without recomputing completed items.

The real-process test SIGKILLs `wtb ingest` part-way and compares `updated_at` in state.db before and
after the rerun. The other tests interrupt the offers, Lens and upload stages in-process with fakes,
so nothing here touches a live site."""

from __future__ import annotations

import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from whatthebook import config as config_mod
from whatthebook.fsutil import atomic_path, write_text
from whatthebook.models import Book, LensResult, Photo, SiteAttempt
from whatthebook.stages import lens as lens_stage
from whatthebook.stages import offers as offers_stage
from whatthebook.stages import parallel
from whatthebook.store import Store

SITES = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]


def _rows(db: Path, stage: str) -> dict[str, str]:
    with sqlite3.connect(db) as c:
        return dict(c.execute("SELECT item_id, updated_at FROM results WHERE stage=?", (stage,)).fetchall())


def _photos(folder: Path, n: int) -> list[Path]:
    folder.mkdir(parents=True)
    rng = np.random.default_rng(7)
    out = []
    for i in range(n):  # noise does not compress: each photo takes real work to normalise
        arr = rng.integers(0, 255, (1500, 2000, 3), dtype=np.uint8)
        p = folder / f"2026_{i:03d}.jpg"
        Image.fromarray(arr).save(p, quality=92)
        out.append(p)
    return out


def test_ingest_resumes_after_sigkill(tmp_path):
    photos = _photos(tmp_path / "photos", 30)
    work = tmp_path / "work"
    db = work / "state.db"
    env = {**os.environ, "WTB_WORK_DIR": str(work)}
    cmd = [sys.executable, "-m", "whatthebook.cli", "ingest", str(tmp_path / "photos")]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            if db.exists() and len(_rows(db, "ingest")) >= 5:
                break
        except sqlite3.OperationalError:  # the file exists before the CLI has created its table
            pass
        time.sleep(0.01)
    proc.send_signal(signal.SIGKILL)
    proc.wait()
    before = _rows(db, "ingest")
    assert 5 <= len(before) < len(photos), f"kill landed outside the stage: {len(before)} rows"

    done = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    after = _rows(db, "ingest")
    assert len(after) == len(photos)
    assert {k: after[k] for k in before} == before  # completed items were not recomputed
    for f in (work / "norm").glob("*.jpg"):  # no half-written normalised photo survives the kill
        Image.open(f).verify()
    assert len(list((work / "norm").glob("*.jpg"))) == len(photos)


class _Interrupt(BaseException):
    """Stands in for Ctrl-C / a dying process between two attempts."""


def _book(i: int) -> Book:
    return Book(id=f"b{i}", photo_ids=[f"p{i}"], author="A", title=f"T{i}", status="auto")


def test_offers_resume_after_interrupt(tmp_path, monkeypatch):
    store = Store(tmp_path / "state.db")
    books = [_book(i) for i in range(4)]
    calls: list[tuple[str, str]] = []
    plan = {"amazon": "none", "ebay": "blocked"}  # ok elsewhere; blocked is retried, none is final
    kill = {"after": 6}  # b0 tries all 5 sites (only 2 ok before thriftbooks), b1 gets abebooks, then the kill

    def fake_attempt(br, site, book, stem, slot, dirs, photos):
        if len(calls) == kill["after"]:
            raise _Interrupt
        calls.append((book.id, site))
        status = plan.get(site, "ok")
        return SiteAttempt(book_id=book.id, site=site, status=status, price="5.00" if status == "ok" else "",
                           currency="USD" if status == "ok" else "")

    def run_all():
        for b in books:
            offers_stage.run_book(None, b, store, SITES, b.id, {}, want=3, log=lambda m: None)

    def stamps():
        return {(i, s): t for s in SITES for i, t in _rows(tmp_path / "state.db", "offers:" + s).items()}

    monkeypatch.setattr(offers_stage, "attempt_site", fake_attempt)
    with pytest.raises(_Interrupt):
        run_all()
    assert calls == [("b0", s) for s in SITES] + [("b1", "abebooks")]
    before = stamps()

    calls.clear()
    kill["after"] = -1
    plan["ebay"] = "ok"  # the shop answers again
    run_all()
    after = stamps()

    assert [c for c in calls if c[0] in ("b0", "b1")] == [("b0", "ebay"), ("b1", "amazon"), ("b1", "ebay"),
                                                          ("b1", "worldofbooks")]
    final = {k: t for k, t in before.items() if k != ("b0", "ebay")}
    assert {k: after[k] for k in final} == final  # ok/none attempts were not recomputed
    assert after[("b0", "ebay")] != before[("b0", "ebay")]  # the blocked one was
    for b in books:
        ok = [s for s in SITES if (a := store.get_any(b.id, "offers:" + s, offers_stage.VERSION, SiteAttempt))
              and a.status == "ok"]
        assert len(ok) >= 3, (b.id, ok)


def test_parallel_offers_start_nothing_when_cache_is_complete(tmp_path, monkeypatch):
    store = Store(tmp_path / "state.db")
    b = _book(0)
    for s, st in zip(SITES, ["ok", "none", "ok", "ok", "none"]):
        store.put(b.id, "offers:" + s, offers_stage.VERSION, SiteAttempt(book_id=b.id, site=s, status=st), status=st)
    monkeypatch.setattr(parallel.mp, "get_context", lambda *a: pytest.fail("a worker was started"))
    log = []
    parallel.run_parallel([b], store, SITES, {b.id: "x"}, {}, tmp_path / "profile", want=3, log=log.append)
    assert log == ["nothing to do: every book is complete in the cache"]


def test_cached_lens_result_needs_no_browser(tmp_path):
    store = Store(tmp_path / "state.db")
    photo = Photo(id="abc", path="x.jpg", name="x.jpg", width=1, height=1, phash="0" * 16, norm_path="x.jpg")
    res = LensResult(photo_id="abc", ai_overview="The book shown is ...")
    store.put("abc", lens_stage.stage_name("en"), lens_stage.VERSION, res)
    cfg = config_mod.Config(raw={"paths": {"work_dir": str(tmp_path)}}, root=tmp_path)
    got = lens_stage.run_lens(photo, None, cfg, store, variant="en")  # br=None: any browser use would crash
    assert got == res


def test_atomic_write_keeps_old_file_when_killed_mid_write(tmp_path):
    target = tmp_path / "catalogue.xlsx"
    target.write_text("old")
    with pytest.raises(_Interrupt):
        with atomic_path(target) as tmp:
            tmp.write_text("half")
            raise _Interrupt
    assert target.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["catalogue.xlsx"]
    write_text(target, "new")
    assert target.read_text() == "new"


def test_work_dir_override(monkeypatch, tmp_path):
    monkeypatch.setenv("WTB_WORK_DIR", str(tmp_path / "scratch"))
    assert config_mod.load().work_dir == tmp_path / "scratch"
    monkeypatch.delenv("WTB_WORK_DIR")
    assert config_mod.load().work_dir.name == "work"


def test_parallel_starts_a_later_site_when_an_earlier_one_has_no_offer(tmp_path, monkeypatch):
    """amazon says `none` -> the book needs worldofbooks, whose browser was not needed at the start."""
    import queue as queue_mod
    from types import SimpleNamespace

    answer = {"abebooks": "ok", "amazon": "none", "ebay": "ok", "worldofbooks": "ok", "thriftbooks": "ok"}
    results, started, sent = queue_mod.Queue(), [], []

    class Jobs:
        def __init__(self):
            self.site = None

        def put(self, job):
            if job is None:
                return
            book_id = Book.model_validate_json(job["book"]).id
            sent.append(self.site)
            a = SiteAttempt(book_id=book_id, site=self.site, status=answer[self.site])
            results.put(("done", self.site, a.model_dump_json()))

    class Process:
        def __init__(self, target, args, daemon):
            self.site, self.jobs = args[0], args[2]

        def start(self):
            self.jobs.site = self.site
            started.append(self.site)
            results.put(("ready", self.site, ""))

        def join(self, timeout=None):
            pass

        def is_alive(self):
            return False

    queues = iter([results] + [Jobs() for _ in SITES])
    ctx = SimpleNamespace(Queue=lambda: next(queues), Process=Process)
    monkeypatch.setattr(parallel.mp, "get_context", lambda *a: ctx)
    store = Store(tmp_path / "state.db")
    b = _book(0)
    parallel.run_parallel([b], store, SITES, {b.id: "x"}, {}, tmp_path / "profile", want=3, log=lambda _: None)
    assert started[:3] == ["abebooks", "amazon", "ebay"] and "worldofbooks" in started
    assert "thriftbooks" not in started  # 3 prices reached: never needed
    oks = [s for s in SITES if (a := store.get_any(b.id, "offers:" + s, offers_stage.VERSION, SiteAttempt))
           and a.status == "ok"]
    assert oks == ["abebooks", "ebay", "worldofbooks"]
