from datetime import datetime

import pytest
from openpyxl import load_workbook

from whatthebook.models import Candidate, Claim, LensResult, Photo, PhotoIdentification
from whatthebook.stages.resolve import PhotoEvidence, resolve_groups
from whatthebook.stages.review import apply_decisions, export_review, import_review
from whatthebook.store import Store


def _ev(name, minute, title="", author="", status="ok", cands=()):
    photo = Photo(id=name, path=name, name=name, taken_at=datetime(2026, 10, 22, 12, minute),
                  width=1, height=1, phash="0" * 16, norm_path=f"/nonexistent/{name}")
    return PhotoEvidence(photo=photo, lens=LensResult(photo_id=name, status=status, error="x" if status != "ok" else ""),
                         ident=PhotoIdentification(photo_id=name, claim=Claim(title=title, author=author),
                                                   candidates=list(cands)))


def test_failed_lens_photo_goes_to_review_not_dropped():
    pairs = resolve_groups([_ev("a.jpg", 1, status="failed")], {})
    assert len(pairs) == 1
    book, group = pairs[0]
    assert book.status == "pending_review" and book.photo_names == ["a.jpg"]
    assert any("Lens failed" in r for r in book.reasons)


def test_review_roundtrip(tmp_path):
    cand = Candidate(source="openlibrary", title="Werke", authors=["Eduard Mörike"], language="de")
    pairs = resolve_groups([_ev("m.jpg", 1, "Werke", "Eduard Mörike", cands=[cand]),
                            _ev("x.jpg", 30, status="failed"),
                            _ev("y.jpg", 50, "Something", "Someone")], {})
    assert all(b.status == "pending_review" for b, _ in pairs)
    path = tmp_path / "review.xlsx"
    assert export_review(pairs, path) == 3

    wb = load_workbook(path)
    ws = wb["review"]
    header = [c.value for c in ws[1]]
    col = {h: i + 1 for i, h in enumerate(header)}
    assert "Mörike" in ws.cell(row=2, column=col["candidates"]).value
    ws.cell(row=2, column=col["action"], value="override")
    ws.cell(row=2, column=col["publisher"], value="Insel")
    ws.cell(row=2, column=col["year"], value="1961")
    ws.cell(row=3, column=col["action"], value="reject")
    ws.cell(row=3, column=col["note"], value="not a book")
    wb.save(path)  # row 4 left blank: stays pending

    store = Store(tmp_path / "state.db")
    ds = import_review(path, store)
    assert [d.action for d in ds] == ["override", "reject"]
    books = {b.photo_names[0]: b for b in apply_decisions([b for b, _ in pairs], store)}
    assert books["m.jpg"].status == "accepted"
    assert books["m.jpg"].publisher == "Insel" and books["m.jpg"].year == 1961 and books["m.jpg"].year_certain
    assert books["x.jpg"].status == "rejected"
    assert books["y.jpg"].status == "pending_review"


def test_override_without_fields_is_an_error(tmp_path):
    pairs = resolve_groups([_ev("y.jpg", 50, "Something", "Someone")], {})
    path = tmp_path / "review.xlsx"
    export_review(pairs, path)
    wb = load_workbook(path)
    ws = wb["review"]
    header = [c.value for c in ws[1]]
    ws.cell(row=2, column=header.index("action") + 1, value="override")
    wb.save(path)
    with pytest.raises(ValueError):
        import_review(path, Store(tmp_path / "state.db"))


def test_reviewer_can_add_a_missed_book(tmp_path):
    pairs = resolve_groups([_ev("h.jpg", 1, "Sämtliche Werke", "Heinrich Heine")], {})
    path = tmp_path / "review.xlsx"
    export_review(pairs, path)
    wb = load_workbook(path)
    ws = wb["review"]
    header = [c.value for c in ws[1]]
    col = {h: i + 1 for i, h in enumerate(header)}
    for k, v in {"photos": "h.jpg", "action": "add", "author": "Eduard Mörike", "title": "Werke",
                 "language": "de"}.items():
        ws.cell(row=3, column=col[k], value=v)
    wb.save(path)
    store = Store(tmp_path / "state.db")
    import_review(path, store)
    books = apply_decisions([b for b, _ in pairs], store)
    assert len(books) == 2
    added = books[-1]
    assert added.status == "accepted" and added.author == "Eduard Mörike" and added.photo_names == ["h.jpg"]
    assert books[0].status == "pending_review"


def test_unknown_language_goes_to_review():
    ev = _ev("z.jpg", 1, "123 456", "Someone")
    ev.ident.claim.publisher = "Somepub"
    book, _ = resolve_groups([ev], {})[0]
    assert book.language == ""
    assert book.status == "pending_review" and "language unknown" in book.reasons


def test_exception_action_keeps_books_out_and_can_add(tmp_path):
    pairs = resolve_groups([_ev("h.jpg", 1, "Sämtliche Werke", "Heinrich Heine")], {})
    path = tmp_path / "review.xlsx"
    export_review(pairs, path)
    wb = load_workbook(path)
    ws = wb["review"]
    col = {c.value: i + 1 for i, c in enumerate(ws[1])}
    ws.cell(row=2, column=col["action"], value="exception")
    for k, v in {"photos": "h.jpg", "action": "exception", "author": "Eduard Mörike", "title": "Werke"}.items():
        ws.cell(row=3, column=col[k], value=v)
    wb.save(path)
    store = Store(tmp_path / "state.db")
    import_review(path, store)
    books = apply_decisions([b for b, _ in pairs], store)
    assert [b.status for b in books] == ["exception", "exception"]
    assert books[1].author == "Eduard Mörike"


def test_free_text_action_is_rejected(tmp_path):
    pairs = resolve_groups([_ev("y.jpg", 50, "Something", "Someone")], {})
    path = tmp_path / "review.xlsx"
    export_review(pairs, path)
    wb = load_workbook(path)
    ws = wb["review"]
    col = {c.value: i + 1 for i, c in enumerate(ws[1])}
    ws.cell(row=2, column=col["action"], value="research more")
    wb.save(path)
    with pytest.raises(ValueError, match="unknown action"):
        import_review(path, Store(tmp_path / "state.db"))


def test_photos_cell_links_to_the_original_photo(tmp_path):
    img = tmp_path / "IMG 1.jpg"
    img.write_bytes(b"x")
    ev = _ev("IMG 1.jpg", 1, "Werke", "Eduard Mörike")
    ev.photo.path = str(img)
    pairs = resolve_groups([ev, _ev("gone.jpg", 40, "Other", "Someone")], {})
    path = tmp_path / "review.xlsx"
    export_review(pairs, path)
    ws = load_workbook(path)["review"]
    col = [c.value for c in ws[1]].index("photos") + 1
    linked = {ws.cell(row=r, column=col).value: ws.cell(row=r, column=col).hyperlink for r in (2, 3)}
    assert linked["IMG 1.jpg"].target == img.resolve().as_uri()
    assert linked["gone.jpg"] is None  # no file on disk: no dead link
