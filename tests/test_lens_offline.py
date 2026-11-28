"""Lens stage with a fake browser: a block cleared by going back to the image-only page never yields
image-only results saved as the query's."""

import json

from whatthebook import config as config_mod
from whatthebook.models import Photo
from whatthebook.stages import lens as lens_stage
from whatthebook.store import Store

QUERY = "bibliographic record of this book: title, author, publisher, year; where to buy a used copy"
IMAGE_TEXT = "Visual matches\nAI Overview\nThe book shown is Der Steppenwolf.\n" + "x" * 700
QUERY_TEXT = "Visual matches\nAI Overview\nDer Steppenwolf, Hermann Hesse, Suhrkamp 1974.\n" + "y" * 700
BLOCK_TEXT = "Verifying your request\nYou'll be able to continue in a few seconds. Don't refresh this page."
LINKS = ["AbeBooks\nDer Steppenwolf - Hermann Hesse"]


class FakeBrowser:
    """Google refuses the first `refusals` queries; the human clears each block with "back"."""

    def __init__(self, refusals):
        self.refusals = refusals
        self.page = {"text": "", "query": False}
        self.typed = 0
        self.cdp = self
        self.pacer = type("P", (), {"wait": lambda self, d: 0})()
        self.captchas = self.missed = 0

    # cdp
    def open(self, url): self.page.update(text="Search by image", query=False)
    def click(self, sel): pass
    def select(self, sel, timeout=10): return self
    def send_file(self, path): self.page.update(text=IMAGE_TEXT, query=False)
    def type(self, sel, text):
        self.typed += 1
        if self.typed <= self.refusals:
            self.page.update(text=BLOCK_TEXT, query=True)
        else:
            self.page.update(text=QUERY_TEXT, query=True)
    def get_current_url(self): return "https://www.google.com/search"
    def get_page_source(self):
        return "<html>" + (f'<textarea>{QUERY}</textarea>' if self.page["query"] else "") + self.page["text"]
    def save_screenshot(self, path): pass
    def evaluate(self, js):
        if "innerText : ''" in js:
            return self.page["text"]
        return json.dumps(LINKS)

    # Browser
    def text(self): return self.page["text"]
    def is_blocked(self): return "verifying your request" in self.page["text"].lower()
    def wait_for_human_if_blocked(self, check=None):
        if self.is_blocked():
            self.captchas += 1
            self.page.update(text=IMAGE_TEXT, query=False)  # the human presses "back"
        return True


def _run(tmp_path, monkeypatch, refusals):
    monkeypatch.setattr(lens_stage.time, "sleep", lambda s: None)
    cfg = config_mod.Config(raw={"paths": {"work_dir": str(tmp_path)}}, root=tmp_path)
    store = Store(tmp_path / "state.db")
    photo = Photo(id="p0", path="x.jpg", name="x.jpg", width=1, height=1, phash="0" * 16, norm_path="x.jpg")
    br = FakeBrowser(refusals)
    return lens_stage.run_lens(photo, br, cfg, store, variant="en", query_text=QUERY), br


def test_query_is_typed_again_after_the_human_goes_back(tmp_path, monkeypatch):
    res, br = _run(tmp_path, monkeypatch, refusals=1)
    assert br.typed == 2 and res.captchas == 1
    assert res.status == "ok" and "Suhrkamp 1974" in res.ai_overview  # the query's results, not image-only


def test_second_refusal_is_blocked_with_no_results(tmp_path, monkeypatch):
    res, br = _run(tmp_path, monkeypatch, refusals=2)
    assert br.typed == 2
    assert res.status == "blocked" and lens_stage.is_empty(res)  # empty: the next run retries it
    assert "query not applied" in res.error


def test_no_block_types_the_query_once(tmp_path, monkeypatch):
    res, br = _run(tmp_path, monkeypatch, refusals=0)
    assert br.typed == 1 and res.status == "ok" and res.captchas == 0
