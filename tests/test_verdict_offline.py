"""Proof-sheet verdicts are read strictly: only a clear yes accepts, a clear no rejects, anything else stops."""

from datetime import datetime, timezone

import pytest
import typer
from openpyxl import Workbook

from whatthebook.models import PriceVerdict, verdict_kind, verdict_reason


@pytest.mark.parametrize("text", ["✓ так", "✓", "✔", "так", "Так", "ok", "OK", "Accept", "yes", "+"])
def test_accept(text):
    assert verdict_kind(text) == "accept"


@pytest.mark.parametrize("text", ["✗ не та книга", "✗ інше", "✘", "x", "X не та ціна", "х", "ні", "Ні, інше видання",
                                  "no", "reject", "-"])
def test_reject(text):
    assert verdict_kind(text) == "reject"


@pytest.mark.parametrize("text", ["", "  ", "Не проблема. Ціна правильна", "ok але не впевнений", "так?", "?",
                                  "нормально", "так ні"])
def test_unclear(text):
    assert verdict_kind(text) is None


def test_unclear_is_not_accepted():
    pv = PriceVerdict(book_id="b", site="abebooks", verdict="нормально", decided_at=datetime.now(timezone.utc))
    assert not pv.accepted


def test_reason():
    assert verdict_reason("✗ не та ціна") == "не та ціна"
    assert verdict_reason("ні, інше видання") == "інше видання"
    assert verdict_reason("x") == ""


def _sheet(path, verdicts):
    wb = Workbook()
    ws = wb.active
    ws.title = "Перевірка цін"
    ws.append(["Ваш висновок", "коментар", "book_id", "site"])
    for i, v in enumerate(verdicts):
        ws.append([v, "", f"b{i}", "abebooks"])
    wb.save(path)


def test_import_refuses_unclear_and_records_nothing(tmp_path, monkeypatch):
    from whatthebook import cli

    class Store:
        def __init__(self):
            self.put_calls = 0

        def get_any(self, *a):
            raise AssertionError("must not look up attempts before the whole sheet is checked")

        def put(self, *a):
            self.put_calls += 1

    store = Store()
    path = tmp_path / "proof.xlsx"
    _sheet(path, ["✓ так", "ні", "можливо"])
    with pytest.raises(typer.Exit):
        cli._import_verdicts(store, path)
    assert store.put_calls == 0
