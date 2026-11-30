"""Offline tests for stages 5-6 (M4): edition rules, page details, caching and the per-book outcome."""

from decimal import Decimal

from whatthebook.models import Book, SiteAttempt
from whatthebook.sites.abebooks import parse_listings
from whatthebook.sites.base import Offer, SiteBook, edition_compatible, matches_book, page_edition, volume_no
from whatthebook.stages import offers as st
from whatthebook.store import Store
from whatthebook.textutil import publisher_match, to_isbn10


def offer(**kw) -> Offer:
    base = dict(site="x", url="u", price=Decimal("5"), currency="USD", condition="Used - Good",
                title="Lectures on Rhetoric and Belles Lettres", author="Adam Smith")
    base.update(kw)
    return Offer(**base)


SMITH = SiteBook(key="s", title="Lectures on Rhetoric and Belles Lettres", author="Adam Smith",
                 publisher="Liberty Fund, Inc", year=1985)


def test_to_isbn10():
    assert to_isbn10("9780195126716") == "0195126718"
    assert to_isbn10("9780865970113") == "0865970114"
    assert to_isbn10("9791234567896") == ""  # 979 has no ISBN-10
    assert to_isbn10("") == ""


def test_publisher_aliases():
    assert publisher_match("Clarendon Press / Oxford University Press", "OUP")
    assert publisher_match("Liberty Fund, Inc", "Liberty Fund")
    assert not publisher_match("Liberty Fund, Inc", "Oxford University Press")


def test_edition_rules():
    assert edition_compatible(offer(publisher="Liberty Fund", year=1985), SMITH)[0]
    assert not edition_compatible(offer(publisher="Oxford University Press", year=1983), SMITH)[0]
    assert edition_compatible(offer(), SMITH)[0]  # states neither: acceptable (with a note)
    # the year only counts when the book's year is certain
    assert edition_compatible(offer(publisher="Liberty Fund", year=2001), SMITH)[0]
    certain = SMITH.model_copy(update={"year_certain": True})
    assert not edition_compatible(offer(publisher="Liberty Fund", year=2001), certain)[0]
    assert edition_compatible(offer(publisher="Liberty Fund", year=1986), certain)[0]
    assert edition_compatible(offer(publisher="Liberty Fund", year=2001, extra={"text": "Reprint of the 1985 ed."}), certain)[0]
    # an offer found by the book's ISBN is that edition, whatever imprint the listing names
    assert edition_compatible(offer(publisher="Bantam", extra={"pinned": True}), SMITH)[0]
    # a page that states another ISBN is another edition
    pinned_book = SMITH.model_copy(update={"isbn": "9780865970526"})
    assert not edition_compatible(offer(extra={"isbn13": "9780198281856"}), pinned_book)[0]


def test_volumes():
    assert volume_no("Selected Works of Rudyard Kipling, Volume Three") == 3
    assert volume_no("The Ideologies of Theory, Vol. 2") == 2
    assert volume_no("Werke. Zweiter Band") == 2
    assert volume_no("Adam Smith: An Enlightened Life") is None
    kip = SiteBook(key="k", title="Selected Works of Rudyard Kipling, Volume Three", author="Rudyard Kipling")
    o = offer(title="Selected Works of Rudyard Kipling Volume One", author="Kipling")
    assert not matches_book(o, kip)[0]
    assert not matches_book(o.model_copy(update={"title": "Selected Works of Rudyard Kipling"}), kip)[0]
    assert matches_book(o.model_copy(update={"title": "Selected Works of Rudyard Kipling, Vol. 3"}), kip)[0]


def test_print_on_demand_and_ebook_rejected():
    assert not matches_book(offer(extra={"text": "This book is printed on demand. Print on Demand"}), SMITH)[0]
    assert not matches_book(offer(format="Kindle Edition"), SMITH)[0]
    assert not matches_book(offer(condition="New"), SMITH)[0]


def test_page_edition():
    amazon = "Publisher ‏ : ‎ Princeton University Press; Reprint edition (March 6, 2018)\nLanguage : English"
    assert page_edition(amazon) == {"publisher": "Princeton University Press", "year": 2018}
    wob = "ISBN 13 9780553805093 ISBN 10 0553805096 Title The Snowball Binding Type Hardback\nPublisher Random House USA Inc Year published 2008-09-29 Number of pages 976"
    d = page_edition(wob)
    assert d["publisher"] == "Random House USA Inc" and d["year"] == 2008 and d["isbn13"] == "9780553805093"
    tb = "Format: Hardcover Language: English ISBN: 0553805096 ISBN13: 9780553805093 Release Date: September 2008\nPublisher: Random House Publishing Group Length: 960 Pages"
    d = page_edition(tb)
    assert d["publisher"] == "Random House Publishing Group" and d["isbn13"] == "9780553805093"
    assert page_edition("no details here") == {}


def test_abebooks_listing_parse():
    items = [{"url": "https://www.abebooks.com/x", "title": "Lectures on Rhetoric and Belles Lettres",
              "author": "Smith, Adam", "price": "US$ 12.50", "condition": "Condition: Very Good",
              "text": "Smith, Adam\nLanguage: English\nPublished by Liberty Fund, 1985\nISBN 10 / ISBN 13: \n0865970521\n / \n9780865970526 \nSOFTCOVER\nThis item doesn't ship to Ukraine"}]
    o = parse_listings(items, pinned=False)[0]
    assert (o.price, o.publisher, o.year, o.format) == (Decimal("12.50"), "Liberty Fund", 1985, "Softcover")
    assert o.condition == "Very Good" and o.ships_note and o.extra["pinned"] is False
    assert o.extra["isbn13"] == "9780865970526" and o.extra["language"] == "en"
    assert matches_book(o, SMITH.model_copy(update={"language": "en"}))[0]
    assert not matches_book(o, SMITH.model_copy(update={"language": "de"}))[0]  # another language


def test_book_slugs_dedupe():
    bs = [Book(id="a", photo_ids=[], title="Adam Smith: An Enlightened Life"),
          Book(id="b", photo_ids=[], title="Adam Smith: His Life, Thought, and Legacy"),
          Book(id="c", photo_ids=[], title="The Snowball")]
    assert st.book_slugs(bs) == {"a": "Adam_Smith", "b": "Adam_Smith_2", "c": "The_Snowball"}


def _att(site, status, **kw):
    return SiteAttempt(book_id="b1", site=site, status=status, **kw)


def test_run_book_caching_and_stop_at_three(tmp_path, monkeypatch):
    store = Store(tmp_path / "s.db")
    book = Book(id="b1", photo_ids=[], title="T", author="A", status="auto_flagged")
    store.put("b1", "offers:abebooks", st.VERSION, _att("abebooks", "ok", price="5.00"), status="ok")
    store.put("b1", "offers:amazon", st.VERSION, _att("amazon", "blocked"), status="blocked")
    store.put("b1", "offers:ebay", st.VERSION, _att("ebay", "none"), status="none")
    calls = []

    def fake(br, site, b, stem, slot, dirs, photos):
        calls.append((site, slot))
        return _att(site, {"amazon": "ok", "worldofbooks": "ok", "thriftbooks": "ok"}[site], price="1.00")
    monkeypatch.setattr(st, "attempt_site", fake)
    res = st.run_book(None, book, store, st.DEFAULT_SITES, "T", {}, log=lambda _: None)
    # abebooks (cached ok) and ebay (cached none) are not re-run; blocked amazon is retried;
    # thriftbooks is not needed once 3 sites are ok
    assert calls == [("amazon", 2), ("worldofbooks", 3)]
    assert [a.status for a in res] == ["ok", "ok", "none", "ok"]
    assert store.get_any("b1", "offers:amazon", st.VERSION, SiteAttempt).status == "ok"
    oc = st.book_outcome(book, res, st.DEFAULT_SITES)
    assert oc["outcome"] == "priced" and oc["not_needed"] == ["thriftbooks"]
    assert st.NOTE_EDITION in oc["notes"]


def test_book_outcomes():
    book = Book(id="b1", photo_ids=[], title="T", author="A", status="auto")
    sites = st.DEFAULT_SITES
    nones = [_att(s, "none") for s in sites]
    assert st.book_outcome(book, nones, sites)["outcome"] == "no_offers"
    blocked = nones[:4] + [_att("thriftbooks", "blocked")]
    assert st.book_outcome(book, blocked, sites)["outcome"] == "pending_retry"  # never "no offers"
    one = [_att("abebooks", "ok")] + nones[1:]
    oc = st.book_outcome(book, one, sites)
    assert oc["outcome"] == "priced_partial" and "пропозицій: 1 з 3" in oc["notes"]


def test_wanted_sites_matches_sequential_order():
    from whatthebook.stages.parallel import wanted_sites
    S = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]
    assert wanted_sites({}, set(), S, 3) == ["abebooks", "amazon", "ebay"]  # start 3 at once
    # amazon came back "none": exactly one more site is started
    assert wanted_sites({"abebooks": "ok", "amazon": "none"}, {"ebay"}, S, 3) == ["worldofbooks"]
    # a running site counts as a possible ok: nothing speculative beyond 3
    assert wanted_sites({"abebooks": "ok"}, {"amazon", "ebay"}, S, 3) == []
    assert wanted_sites({"abebooks": "ok", "amazon": "ok", "ebay": "ok"}, set(), S, 3) == []
    # blocked/error in this run: move on (as the sequential loop does)
    assert wanted_sites({"abebooks": "error", "amazon": "ok", "ebay": "ok"}, set(), S, 3) == ["worldofbooks"]
    assert wanted_sites({s: "none" for s in S}, set(), S, 3) == []


def test_parallel_kept_prices_equal_sequential():
    """Simulate any finishing order: the ok sites kept are the first 3 in priority order, as sequentially."""
    import itertools
    import random
    from whatthebook.stages.parallel import wanted_sites
    S = ["abebooks", "amazon", "ebay", "worldofbooks", "thriftbooks"]
    for outcome in itertools.product(["ok", "none"], repeat=5):
        truth = dict(zip(S, outcome))
        seq = [s for s in S if truth[s] == "ok"][:3]
        for seed in range(5):
            rnd, res, running = random.Random(seed), {}, set()
            while True:
                running |= set(wanted_sites(res, running, S, 3))
                if not running:
                    break
                s = rnd.choice(sorted(running))
                running.discard(s)
                res[s] = truth[s]
            kept = [s for s in S if res.get(s) == "ok"][:3]
            assert kept == seq, (truth, res)
            assert sum(res.get(s) == "ok" for s in S) <= 3 + 0  # never more ok sites fetched than needed


def test_ebay_condition_ignores_title():
    from whatthebook.sites.ebay import card_condition
    title = "Old South, New South: Revolutions in t..., Gavin Wright"
    assert card_condition(f"{title}\nOpens in a new window or tab\nPre-Owned\n$7.48", title) == "Pre-Owned"
    assert card_condition("New South\nBrand New · Paperback\n$3.00", "New South") == "Brand New"
    assert card_condition("The New World of the Gothic Fox\nPre-Owned · Hardcover", "The New World of the Gothic Fox") == "Pre-Owned"


def test_index_links_book_to_attempts(tmp_path):
    """index.html: used / not-needed roles follow the report's priority order, and files are linked."""
    from types import SimpleNamespace
    from whatthebook.stages.index import book_attempts, write_index
    store = Store(tmp_path / "work" / "s.db")
    shot = tmp_path / "output" / "offers" / "screens" / "T-AbeBooks-1.jpg"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"jpg")
    book = Book(id="b1", photo_ids=[], title="T", author="A", status="auto")
    store.put_json("_all", "books", 1, [book.model_dump(mode="json")])
    for s, status in [("abebooks", "ok"), ("amazon", "none"), ("ebay", "ok"), ("worldofbooks", "ok"), ("thriftbooks", "ok")]:
        store.put("b1", "offers:" + s, st.VERSION, _att(s, status, price="1.00", screenshot=str(shot)), status=status)
    roles = [r for _, _, r in book_attempts(store, book, st.DEFAULT_SITES, 3)]
    assert roles == ["used", "none", "used", "used", "unused"]
    cfg = SimpleNamespace(root=tmp_path, output_dir=tmp_path / "output", work_dir=tmp_path / "work")
    page = write_index(cfg, store, st.DEFAULT_SITES, 3).read_text()
    assert "offers/screens/T-AbeBooks-1.jpg" in page and "ok · not needed" in page
    assert (tmp_path / "output" / "README.md").exists()


def test_owner_verdicts_confirm_the_edition(tmp_path):
    """All prices accepted in the proof sheet -> the edition note goes; a changed offer or a ✗ keeps it."""
    from datetime import datetime, timezone
    from whatthebook.models import PriceVerdict
    store = Store(tmp_path / "s.db")
    book = Book(id="b1", photo_ids=[], title="T", author="A", status="auto_flagged")
    atts = [_att(s, "ok", price="5.00") for s in ("abebooks", "amazon")]
    for a in atts:
        a.book_id, a.url = "b1", f"https://{a.site}/x"
    sites = st.DEFAULT_SITES

    def verdict(a, v, price=None):
        store.put("b1", st.VERDICT_PREFIX + a.site, st.VERDICT_VERSION,
                  PriceVerdict(book_id="b1", site=a.site, verdict=v, price=price or a.price, currency=a.currency,
                               url=a.url, decided_at=datetime.now(timezone.utc)))

    assert st.NOTE_EDITION in st.book_outcome(book, atts, sites, 3, st.edition_confirmed(store, atts))["notes"]
    verdict(atts[0], "Accept")
    assert not st.edition_confirmed(store, atts)  # one price still without a verdict
    verdict(atts[1], "Ціна правильна")  # free text is neither yes nor no: not an acceptance
    assert not st.edition_confirmed(store, atts)
    verdict(atts[1], "✓ так")
    oc = st.book_outcome(book, atts, sites, 3, st.edition_confirmed(store, atts))
    assert st.NOTE_EDITION not in oc["notes"] and "пропозицій: 2 з 3" in oc["notes"]
    verdict(atts[1], "Accept", price="9.99")  # the verdict was for another offer
    assert not st.edition_confirmed(store, atts)
    verdict(atts[1], "✗ не те видання")
    assert not st.edition_confirmed(store, atts)
