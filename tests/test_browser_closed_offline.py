"""A browser closed by hand stops the run at once instead of hanging on its dead CDP connection.
A plain `sleep` process stands in for Chromium (offline, no browser)."""

import asyncio
import subprocess
import sys
import time

import pytest

from whatthebook.browser import BrowserClosed, _pid_alive, _watch_browser


def _fake_browser():
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])


def test_closed_browser_interrupts_a_blocked_cdp_wait():
    proc = _fake_browser()
    loop = asyncio.new_event_loop()
    try:
        with pytest.raises(BrowserClosed):
            with _watch_browser(proc.pid, every=0.1):
                loop.call_later(0.3, proc.kill)  # the user closes the window
                t0 = time.monotonic()
                loop.run_until_complete(loop.create_future())  # a CDP call to a dead browser never returns
        assert time.monotonic() - t0 < 5
    finally:
        loop.close()
        proc.kill()
        proc.wait()


def test_closed_browser_is_not_swallowed_by_except_exception():
    proc = _fake_browser()
    with pytest.raises(BrowserClosed):
        with _watch_browser(proc.pid, every=0.1):
            proc.kill()
            for _ in range(50):  # like a stage loop marking one item failed and going on
                try:
                    time.sleep(0.1)
                except Exception:  # noqa: BLE001
                    pytest.fail("BrowserClosed was caught as an ordinary error")
    proc.wait()


def test_watch_ends_quietly_when_the_run_closes_the_browser():
    proc = _fake_browser()
    with _watch_browser(proc.pid, every=0.1):
        time.sleep(0.2)
    proc.kill()  # the program's own teardown closes it after the block
    proc.wait()
    time.sleep(0.4)  # no late BrowserClosed
    assert not _pid_alive(proc.pid)
