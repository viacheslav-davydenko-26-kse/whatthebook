"""The captcha pause: repeated notifications and the missed-in-a-row counter (no browser, fake clock)."""

import queue
from types import SimpleNamespace

from whatthebook import browser
from whatthebook.models import Book, SiteAttempt
from whatthebook.stages import offers, parallel
from whatthebook.store import Store


class Cfg:
    def section(self, name):
        return {"captcha_wait": 180, "captcha_remind": 60} if name == "browser" else {}


def make(monkeypatch):
    clock = SimpleNamespace(now=0.0)
    sent = []
    monkeypatch.setattr(browser.time, "monotonic", lambda: clock.now)
    monkeypatch.setattr(browser.time, "sleep", lambda s: setattr(clock, "now", clock.now + s))
    monkeypatch.setattr(browser, "notify", lambda title, body, tag, urgent=True: sent.append((title, body)))
    monkeypatch.setattr(browser, "alarm", lambda: None)
    cdp = SimpleNamespace(get_current_url=lambda: "https://www.google.com/sorry/index")
    return browser.Browser(SimpleNamespace(cdp=cdp), Cfg()), sent


def test_reminds_until_timeout_and_counts_misses(monkeypatch):
    br, sent = make(monkeypatch)
    assert br.wait_for_human_if_blocked(lambda: True) is False
    assert [t for t, _ in sent] == ["WhatTheBook: captcha"] * 3 + ["WhatTheBook: captcha missed"]
    assert br.wait_for_human_if_blocked(lambda: True) is False
    assert br.missed == 2
    assert "Missed in a row before this one: 1." in sent[4][1]
    assert "www.google.com" in sent[4][1]


def test_solved_captcha_resets_the_counter(monkeypatch):
    br, sent = make(monkeypatch)
    br.missed = 2
    answers = iter([True, False])
    assert br.wait_for_human_if_blocked(lambda: next(answers)) is True
    assert br.missed == 0
    assert sent[-1][0] == "WhatTheBook: captcha cleared"


def test_no_block_sends_nothing(monkeypatch):
    br, sent = make(monkeypatch)
    br.missed = 1
    assert br.wait_for_human_if_blocked(lambda: False) is True
    assert sent == [] and br.missed == 1  # a clean page check alone does not reset the counter


def test_gives_up_after_two_missed_in_a_row(monkeypatch):
    br, _ = make(monkeypatch)
    br.wait_for_human_if_blocked(lambda: True)
    assert not br.give_up
    br.wait_for_human_if_blocked(lambda: True)
    assert br.give_up
    br.missed = 0
    assert not br.give_up


def test_sequential_offers_leave_the_book_after_giving_up(tmp_path, monkeypatch):
    calls = []
    br = SimpleNamespace(give_up=False)

    def fake(br_, site, book, stem, slot, dirs, photos):
        calls.append(site)
        br.give_up = True
        return SiteAttempt(book_id=book.id, site=site, status="blocked")

    monkeypatch.setattr(offers, "attempt_site", fake)
    book = Book(id="b1", photo_ids=[], title="T", author="A", status="auto")
    offers.run_book(br, book, Store(tmp_path / "s.db"), offers.DEFAULT_SITES, "T", {}, log=lambda _: None)
    assert calls == offers.DEFAULT_SITES[:1]


def test_parallel_stopped_site_gets_no_more_books(tmp_path, monkeypatch):
    books = [Book(id=f"b{i}", photo_ids=[], title="T", author="A", status="auto") for i in range(3)]
    results, sent = queue.Queue(), []

    class Jobs:
        def put(self, job):
            if job is not None:
                sent.append(job)
                a = SiteAttempt(book_id=Book.model_validate_json(job["book"]).id, site="ebay", status="blocked")
                results.put(("done_stop", "ebay", a.model_dump_json()))

    class Process:
        def __init__(self, **kw):
            pass

        def start(self):
            results.put(("ready", "ebay", ""))

        def join(self, timeout=None):
            pass

        def is_alive(self):
            return False

    queues = iter([results, Jobs()])
    ctx = SimpleNamespace(Queue=lambda: next(queues), Process=Process)
    monkeypatch.setattr(parallel.mp, "get_context", lambda *a: ctx)
    log = []
    parallel.run_parallel(books, Store(tmp_path / "s.db"), ["ebay"], {b.id: "x" for b in books}, {},
                          tmp_path / "profile", want=3, log=log.append)
    assert len(sent) == 1
    assert any("stopped after missed captchas" in line for line in log)
