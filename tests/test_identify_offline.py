import json
from datetime import datetime
from pathlib import Path

from whatthebook.models import Claim, LensResult, Photo, PhotoIdentification
from whatthebook.stages.candidates import build_claim, parse_ai_overview
from whatthebook.stages.lens import extract_ai_overview, extract_urls, parse_match_lines
from whatthebook.stages.resolve import PhotoEvidence, group_photos
from whatthebook.textutil import (clean_match_title, detect_language, isbns_in_url, to_isbn13,
                                  title_sim)

FX = Path(__file__).parent / "fixtures"


def test_isbn_conversion_and_url_extraction():
    assert to_isbn13("0195126718") == "9780195126716"
    assert isbns_in_url("https://www.amazon.com/Problem-Slavery-Age-Revolution-1770-1823/dp/0195126718") == ["9780195126716"]
    assert isbns_in_url("https://example.com/item/1234567890") == []  # bad checksum


def test_extract_urls_unescapes_and_filters():
    html = 'x "https://www.amazon.com/x/dp/0195126718&quot;,null" y "https://www.google.com/goto?url=a" z'
    assert extract_urls(html) == ["https://www.amazon.com/x/dp/0195126718"]


def test_clean_match_title():
    assert clean_match_title("The Problem of Slavery in the Age of... book by David Brion ...") == \
        "The Problem of Slavery in the Age of"
    assert clean_match_title("The Problem of Slavery in the Age of Emancipation eBook ...") == \
        "The Problem of Slavery in the Age of Emancipation"


def test_language_detection_short_titles():
    assert detect_language("Mała apokalipsa") == "pl"
    assert detect_language("Enciclopedia istoriografiei românești") == "ro"
    assert detect_language("Mann und Frau den Mond betrachtend") == "de"
    assert detect_language("Kompleks polski") == "pl"
    # Very short titles may be undecidable alone; callers add context (match titles) or fall back
    # to the catalogue language — never guess.
    assert detect_language("A Minor Apocalypse") in ("en", "")
    ctx = ". ".join(clean_match_title(t) for t in [
        "A Minor Apocalypse", "A Minor Apocalypse by Tadeusz Konwicki", "A Minor Apocalypse: A Novel ..."])
    assert detect_language(ctx) == "en"


def _lens_from_fixture(name: str) -> LensResult:
    fx = json.loads((FX / name).read_text())
    res = LensResult(photo_id="x", ai_overview=extract_ai_overview(fx["all_text"]))
    res.matches = parse_match_lines(fx.get("all_links", []), "all") + parse_match_lines(fx.get("exact_links", []), "exact")
    return res


def test_lens_fixture_davis():
    lens = _lens_from_fixture("lens_davis_revolution.json")
    assert lens.ai_overview.startswith("The book shown is The Problem of Slavery")
    sources = {m.source for m in lens.matches}
    assert {"AbeBooks", "ThriftBooks", "eBay"} <= sources
    exact = [m for m in lens.matches if m.tab == "exact"]
    assert any(m.extra == "1 Jan 1975" for m in exact)
    claim = build_claim(lens)
    assert title_sim(claim.title, "The Problem of Slavery in the Age of Revolution, 1770-1823") >= 90
    assert claim.author == "historian David Brion Davis" or claim.author.endswith("David Brion Davis")
    assert claim.language == "en"


def test_ai_overview_key_values_romanian():
    fx = json.loads((FX / "lens_enciclopedia_ro.json").read_text())
    claim = parse_ai_overview(extract_ai_overview(fx["all_text"]))
    assert claim.title == "Enciclopedia istoriografiei românești"
    assert claim.publisher.startswith("Editura Științifică și Enciclopedică")
    assert claim.year == 1978
    assert "Ștefănescu" in claim.author


def _ev(name, minute, title, author, lang):
    photo = Photo(id=name, path=name, name=name, taken_at=datetime(2026, 10, 22, 12, minute),
                  width=1, height=1, phash="0" * 16, norm_path=name)
    claim = Claim(title=title, author=author, language=lang)
    return PhotoEvidence(photo=photo, lens=LensResult(photo_id=name),
                         ident=PhotoIdentification(photo_id=name, claim=claim))


def test_grouping_rules():
    evs = [
        _ev("a", 0, "Werke", "E. T. A. Hoffmann", "de"),
        _ev("b", 1, "Werke, Erster Band", "E.T.A. Hoffmann", "de"),
        _ev("c", 2, "A Minor Apocalypse", "Tadeusz Konwicki", "en"),
        _ev("d", 3, "Mała apokalipsa", "Tadeusz Konwicki", "pl"),
        _ev("e", 4, "The Problem of Slavery in the Age of Revolution", "David Brion Davis", "en"),
        _ev("f", 5, "The Problem of Slavery in the Age of Emancipation", "David Brion Davis", "en"),
        _ev("g", 30, "Werke", "E. T. A. Hoffmann", "de"),  # outside the time window
    ]
    groups = {tuple(sorted(e.photo.id for e in g)) for g in group_photos(evs, 180)}
    assert ("a", "b") in groups
    assert ("c",) in groups and ("d",) in groups
    assert ("e",) in groups and ("f",) in groups
    assert ("g",) in groups


def test_core_title():
    from whatthebook.stages.resolve import core_title
    assert core_title("Werke — Erster Band: Fantasiestücke in Callots Manier") == "Werke"
    assert core_title("Werke [or Werke in vier Bänden]") == "Werke"
    assert core_title("Heines sämtliche Werke. 12 Bände in 4 Bänden") == "Heines sämtliche Werke"
    assert core_title("Heines sämtliche Werke in zwölf Bänden. Erster Band. Inhalt: Biographie") == "Heines sämtliche Werke"
    assert core_title("The Problem of Slavery in the Age of Revolution, 1770–1823") == \
        "The Problem of Slavery in the Age of Revolution, 1770–1823"


def test_publisher_match():
    from whatthebook.stages.resolve import _publisher_match
    assert _publisher_match("Thames & Hudson", "Thames and Hudson")
    assert _publisher_match("AKPE", "Andy Kilpatrick Publishing Empire")
    assert _publisher_match("Max Hesses Verlag", "Max Hesse")
    assert _publisher_match("Clarendon Press", "Oxford University Press")
    assert not _publisher_match("Routledge", "University of Minnesota Press")
    assert not _publisher_match("Dalkey Archive Press", "Farrar, Straus and Giroux")


def test_detected_language_does_not_override_catalogue():
    from whatthebook.models import Candidate
    from whatthebook.stages.resolve import resolve_group
    ev = _ev("s", 0, "Lectures on Rhetoric and Belles Lettres", "Adam Smith", "fr")  # guessed from title
    ev.best = Candidate(source="openlibrary", title="Lectures on Rhetoric and Belles Lettres",
                        authors=["Adam Smith"], language="en")
    ev.best_score = 0.95
    ev.ident.claim.publisher = "Liberty Fund"
    book = resolve_group([ev], {})
    assert book.language == "en"


def test_evaluate_rejects_title_fragment(tmp_path):
    from whatthebook.evaluate import evaluate
    from whatthebook.models import Book
    gt = tmp_path / "gt.yaml"
    gt.write_text("items:\n  - id: t1\n    photos: [a.jpg]\n    author: A. J. P. Taylor\n"
                  "    title: The Struggle for Mastery in Europe 1848-1918\n    language: en\n")
    frag = Book(id="b1", photo_ids=["p1"], photo_names=["a.jpg"], author="A. J. P. Taylor",
                title="The", language="en")
    assert evaluate([frag], gt, tmp_path)["summary"]["work_correct"] == 0
    full = frag.model_copy(update={"title": "The Struggle for Mastery in Europe 1848–1918"})
    assert evaluate([full], gt, tmp_path)["summary"]["work_correct"] == 1


def test_empty_lens_result_is_not_ok():
    from whatthebook.stages.lens import is_empty
    assert is_empty(LensResult(photo_id="x"))
    assert not is_empty(LensResult(photo_id="x", ai_overview="This is X by Y"))


def test_volume_part():
    from whatthebook.stages.resolve import volume_part
    assert volume_part("Goethes Werke. Hamburger Ausgabe in 14 Bänden – Register") == "register"
    assert volume_part("Goethes Werke: Hamburger Ausgabe in 14 Bänden – Band 14: Naturwissenschaftliche Schriften II") == "14"
    assert volume_part("Werke — Erster Band: Fantasiestücke") == volume_part("Werke. 1. Band") == "1"
    assert volume_part("Heines sämtliche Werke. 12 Bände in 4 Bänden") == ""  # a set, not a part
    assert volume_part("The Problem of Slavery in the Age of Revolution, 1770–1823") == ""


def test_two_parts_of_one_set_are_not_merged():
    """photos-244: the Register and Band 14 of the Hamburger Ausgabe, shot 39 s apart, became one book."""
    from datetime import datetime

    from whatthebook.models import Claim, LensResult, Photo, PhotoIdentification
    from whatthebook.stages.resolve import PhotoEvidence, group_photos

    def ev(name, sec, title):
        photo = Photo(id=name, path=name, name=name, taken_at=datetime(2026, 11, 24, 13, 51, sec),
                      width=1, height=1, phash="0" * 16, norm_path=name)
        claim = Claim(title=title, author="Johann Wolfgang von Goethe", language="de")
        return PhotoEvidence(photo=photo, lens=LensResult(photo_id=name, status="ok"),
                             ident=PhotoIdentification(photo_id=name, claim=claim))

    reg = ev("a.jpg", 0, "Goethes Werke. Hamburger Ausgabe in 14 Bänden – Register")
    b14 = ev("b.jpg", 39, "Goethes Werke: Hamburger Ausgabe in 14 Bänden – Band 14: Naturwissenschaftliche Schriften II")
    plain = ev("c.jpg", 50, "Goethes Werke. Hamburger Ausgabe")
    assert len(group_photos([reg, b14], 180)) == 2
    assert len(group_photos([b14, plain], 180)) == 1  # a photo that names no part still joins its book
