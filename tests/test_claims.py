import json
from pathlib import Path

from whatthebook.claims import (aimode_claim, name_tail, parse_lead, rules_claim, split_match_title,
                                 strip_title_alternatives)
from whatthebook.models import LensResult
from whatthebook.stages.lens import extract_ai_overview, parse_match_lines

FX = Path(__file__).parent / "fixtures"


def test_name_tail_strips_descriptors_and_honorifics():
    assert name_tail("Marxist literary critic and political theorist Fredric Jameson") == "Fredric Jameson"
    assert name_tail("British historian A. J. P. Taylor") == "A. J. P. Taylor"
    assert name_tail("Prof. Univ. Dr. Ștefan Ștefănescu (Corresponding Member)") == "Ștefan Ștefănescu"
    assert name_tail("German Romantic author E.T.A. Hoffmann") == "E.T.A. Hoffmann"


def test_parse_lead_variants():
    d = parse_lead("This appears to be a paperback copy of Tadeusz Konwicki's political satire novel "
                   "A Minor Apocalypse (published by Aventura/Vintage Books around 1984, translated ...)")
    assert d["author"] == "Tadeusz Konwicki" and d["title"] == "A Minor Apocalypse"
    assert d["publisher"] == "Aventura/Vintage Books"
    d = parse_lead("This title page appears to be from a 1954 edition of The Struggle for Mastery in Europe "
                   "1848–1918 by British historian A. J. P. Taylor, published in Oxford by the Clarendon Press.")
    assert d["title"] == "The Struggle for Mastery in Europe 1848–1918"
    assert d["author"] == "A. J. P. Taylor" and d["publisher"] == "Clarendon Press" and d["year"] == "1954"
    d = parse_lead("This is the first volume (Erster Band) of Heinrich Heines sämtliche Werke in zwölf Bänden, "
                   "featuring a frontispiece portrait and a biography of Heinrich Heine by Gustav Karpeles, "
                   "published in Leipzig by Max Hesses Verlag.")
    assert d["title"] == "Heinrich Heines sämtliche Werke in zwölf Bänden"
    assert "author" not in d  # Karpeles wrote the biography, not the work


def test_split_match_title_shop_formats():
    assert split_match_title("Mann und Frau den Mond betrachtend: Roman : Wajsbrot, Cécile") == \
        ("Mann und Frau den Mond betrachtend: Roman", "Cécile Wajsbrot")
    assert split_match_title("Mała apokalipsa - Tadeusz Konwicki - Doprava zdarma od 499 ...")[1] == "Tadeusz Konwicki"
    assert split_match_title("A Minor Apocalypse by Konwicki, Tadeusz: Very Good Soft ...")[1] == "Tadeusz Konwicki"


def test_rules_claim_romanian_rule_of_three():
    fx = json.loads((FX / "lens_enciclopedia_ro.json").read_text())
    c = rules_claim(LensResult(photo_id="x", ai_overview=extract_ai_overview(fx["all_text"])))
    assert c.title == "Enciclopedia istoriografiei românești"
    assert c.author == "Ștefan Ștefănescu"  # coordinator, since the work has > 3 authors
    assert c.year == 1978 and c.language == "ro"


def test_rules_claim_davis():
    fx = json.loads((FX / "lens_davis_revolution.json").read_text())
    lens = LensResult(photo_id="x", ai_overview=extract_ai_overview(fx["all_text"]),
                      matches=parse_match_lines(fx["all_links"], "all"))
    c = rules_claim(lens)
    assert c.author == "David Brion Davis"
    assert c.title.startswith("The Problem of Slavery in the Age of Revolution")
    assert c.language == "en" and not c.multi_object


def test_aimode_claim_splits_stray_volume():
    ans = json.loads((FX / "aimode_heine_spines.json").read_text())["answer"]
    c = aimode_claim(LensResult(photo_id="x", aimode_answer=ans))
    assert c.author == "Heinrich Heine" and c.multi_object
    assert any(o.author == "Eduard Mörike" for o in c.others)
    assert "1-3" in c.volumes and "10-12" in c.volumes


def test_strip_title_alternatives():
    assert strip_title_alternatives("Werke [or Werke in vier Bänden]") == "Werke"
    assert strip_title_alternatives("Mała apokalipsa (Polish edition)") == "Mała apokalipsa"
    # editor-supplied brackets that are not alternatives stay
    assert strip_title_alternatives("[Gedichte] Ausgewählte Werke") == "[Gedichte] Ausgewählte Werke"


def test_anthology_author_is_the_editor_not_various():
    from whatthebook.claims import rules_claim
    from whatthebook.models import LensResult
    ai = ("The book shown is Romanian Short Stories (published as part of The World's Classics series, No. 615).\n"
          "Bibliographic Record\n"
          "Title: Romanian Short Stories (With an Introduction by Olivia Manning)\n"
          "Author / Contributors: Various Romanian authors (including Ion Creangă); selected and introduced by Olivia Manning\n"
          "Publisher: Oxford University Press (London / New York)\n"
          "Publication Year: 1971\n")
    c = rules_claim(LensResult(photo_id="x", ai_overview=ai))
    assert c.title == "Romanian Short Stories"
    assert c.author == "Olivia Manning"
