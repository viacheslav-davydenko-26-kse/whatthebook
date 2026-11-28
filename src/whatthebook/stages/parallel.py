"""Parallel offers (M4 speed-up): one browser per site, each in its own process with its own copy of the
browser profile, so different shops are searched at the same time. Per-domain pacing is unchanged
(each domain is only ever used by its own worker), and the result is the same as the sequential order:
a site is only started while fewer than `want` earlier sites are ok or still running, so the kept
prices are always the first `want` ok sites in priority order.

Books are pipelined: an idle worker takes the first book that needs its site now."""

from __future__ import annotations

import multiprocessing as mp
import queue
import shutil
import traceback
from collections.abc import Callable
from pathlib import Path

from ..models import Book, SiteAttempt
from ..store import Store
from .offers import STAGE_PREFIX, VERSION, attempt_site, photo_paths

FINAL = ("ok", "none", "exception")


def wanted_sites(results: dict[str, str], running: set[str], sites: list[str], want: int) -> list[str]:
    """Sites to start now for one book. `results` holds this run's (or cached final) statuses.
    A running site counts as a possible ok, so nothing is started speculatively beyond `want`."""
    out, budget = [], want
    for s in sites:
        if budget <= 0:
            break
        st = results.get(s)
        if st == "ok" or s in running:
            budget -= 1
        elif st is not None:  # none / blocked / error in this run: move on to the next site
            continue
        else:
            out.append(s)
            budget -= 1
    return out


def profile_for(base: Path, site: str) -> Path:
    """A per-site copy of the main profile (cookies, consent, eBay location), made once."""
    dst = base.parent / f"{base.name}-{site}"
    if not dst.exists() and base.exists():
        shutil.copytree(base, dst, symlinks=True, ignore_dangling_symlinks=True,
                        ignore=shutil.ignore_patterns("Singleton*", "*Cache*", "*cache*", "Crashpad", "*.lock", "lockfile",
                                                    "WasmTtsEngine", "OnDeviceHeadSuggestModel"))
    return dst


def _worker(site: str, profile: str, jobs: mp.Queue, results: mp.Queue) -> None:
    from .. import config as config_mod
    from ..browser import BrowserClosed, open_browser
    cfg = config_mod.load()
    try:
        with open_browser(cfg, Path(profile)) as br:
            results.put(("ready", site, ""))
            while True:
                job = jobs.get()
                if job is None:
                    break
                book = Book.model_validate_json(job["book"])
                dirs = {k: Path(v) for k, v in job["dirs"].items()}
                try:
                    a = attempt_site(br, site, book, job["stem"], job["slot"], dirs, job["photos"])
                except Exception:  # the browser is gone: report and stop this worker
                    results.put(("fatal", site, traceback.format_exc(limit=2)))
                    return
                if br.give_up:  # one message, so the scheduler never hands this worker another book
                    print(f"[{site}] {br.stop_message()}", flush=True)
                    results.put(("done_stop", site, a.model_dump_json()))
                    return
                results.put(("done", site, a.model_dump_json()))
    except Exception:
        results.put(("fatal", site, traceback.format_exc(limit=2)))
    except BrowserClosed:  # this site's window was closed by hand: report, so the scheduler does not wait on it
        results.put(("fatal", site, "the browser window was closed"))


def run_parallel(books: list[Book], store: Store, sites: list[str], stems: dict[str, str],
                 dirs: dict[str, Path], profile: Path, redo: bool = False, want: int = 3,
                 log: Callable[[str], None] = print) -> None:
    results: dict[str, dict[str, str]] = {}
    for b in books:
        results[b.id] = {}
        for s in sites:
            a = None if redo else store.get_any(b.id, STAGE_PREFIX + s, VERSION, SiteAttempt)
            if a and a.status in FINAL:
                results[b.id][s] = a.status
    running: dict[str, set[str]] = {b.id: set() for b in books}

    def needed_now() -> set[str]:
        return {s for b in books for s in wanted_sites(results[b.id], running[b.id], sites, want)}

    if not needed_now():
        log("nothing to do: every book is complete in the cache")
        return
    ctx = mp.get_context("spawn")
    res_q: mp.Queue = ctx.Queue()
    workers: dict[str, tuple] = {}

    def start_needed() -> None:
        """Start a worker for every site a book needs now and that has none yet. Called again after each
        result: a `none` on an early site makes a book need the next one (World of Books, ThriftBooks),
        whose browser was not needed at the start (fixed 2026-11-28: such books used to stay partial)."""
        need = needed_now()
        for s in sites:
            if s in need and s not in workers:
                jq: mp.Queue = ctx.Queue()
                p = ctx.Process(target=_worker, args=(s, str(profile_for(profile, s)), jq, res_q), daemon=True)
                p.start()
                workers[s] = (p, jq)

    start_needed()
    idle: set[str] = set()
    busy: dict[str, Book] = {}
    dead: set[str] = set()
    by_id = {b.id: b for b in books}
    photos = {b.id: photo_paths(b, store) for b in books}
    done_books: set[str] = set()
    try:
        while True:
            # dispatch: each idle worker takes the first book that needs its site now
            for s in sorted(idle):
                for b in books:
                    if s in wanted_sites(results[b.id], running[b.id], sites, want):
                        slot = sum(1 for x in sites if results[b.id].get(x) == "ok") + len(running[b.id]) + 1
                        workers[s][1].put({"book": b.model_dump_json(), "stem": stems[b.id], "slot": slot,
                                           "dirs": {k: str(v) for k, v in dirs.items()}, "photos": photos[b.id]})
                        running[b.id].add(s)
                        busy[s] = b
                        idle.discard(s)
                        break
            start_needed()  # a site that became needed since the last result (a dead site stays in workers)
            starting = set(workers) - idle - set(busy) - dead
            if not busy and not starting:
                break  # every live worker is idle and no book needs its site: done (or only dead sites left)
            try:
                kind, site, payload = res_q.get(timeout=1800)
            except queue.Empty:
                log("*** no worker reported for 30 min; stopping ***")
                break
            if kind == "ready":
                idle.add(site)
                log(f"[{site}] browser ready")
            elif kind == "fatal":
                dead.add(site)
                idle.discard(site)
                b = busy.pop(site, None)
                if b:
                    running[b.id].discard(site)
                    results[b.id][site] = "error"  # not cached: retried on the next run
                log(f"*** [{site}] worker stopped (browser closed?), its remaining books stay pending: {payload.strip()[-200:]}")
            else:
                a = SiteAttempt.model_validate_json(payload)
                store.put(a.book_id, STAGE_PREFIX + a.site, VERSION, a, status=a.status)
                running[a.book_id].discard(site)
                results[a.book_id][site] = a.status
                busy.pop(site, None)
                if kind == "done_stop":
                    dead.add(site)
                    log(f"*** [{site}] stopped after missed captchas; its remaining books stay pending")
                else:
                    idle.add(site)
                b = by_id[a.book_id]
                log(f"  {b.title[:40]:40} {site:12} {a.status:7} {a.price} {a.currency} seen={a.offers_seen} "
                    f"ok={a.offers_ok} {a.seconds}s {a.error[:80]} {'; '.join(a.notes)[:80]}")
                if not running[b.id] and not wanted_sites(results[b.id], set(), sites, want) and b.id not in done_books:
                    done_books.add(b.id)
                    n = sum(1 for x in sites if results[b.id].get(x) == "ok")
                    log(f"[{len(done_books)}/{len(books)}] done: {b.title[:60]} ({n} prices)")
    finally:
        for s, (p, jq) in workers.items():
            try:
                jq.put(None)
            except Exception:  # noqa: BLE001
                pass
        for s, (p, jq) in workers.items():
            p.join(timeout=30)
            if p.is_alive():
                p.terminate()
