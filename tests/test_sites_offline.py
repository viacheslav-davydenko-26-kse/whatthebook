from decimal import Decimal

from whatthebook.sites.base import Offer, SpikeBook, matches_book, parse_price
from whatthebook.stages.capture import slug


def test_parse_price():
    assert parse_price("US$ 7.98") == (Decimal("7.98"), "USD")
    assert parse_price("£45.99") == (Decimal("45.99"), "GBP")
    assert parse_price("$24\n95") == (Decimal("24.95"), "USD")  # Amazon whole/fraction split
    assert parse_price("$1,234.50") == (Decimal("1234.50"), "USD")
    assert parse_price("816", "UAH") == (Decimal("816.00"), "UAH")
    assert parse_price("PLN 19.00", "USD") == (Decimal("19.00"), "PLN")  # eBay seller abroad (M4)
    assert parse_price("19,00 zł", "USD") == (Decimal("19.00"), "PLN")
    assert parse_price("C $12.50", "USD") == (Decimal("12.50"), "CAD")
    assert parse_price("RON 45.00", "USD") == (Decimal("45.00"), "RON")
    assert parse_price("US $10.61", "USD") == (Decimal("10.61"), "USD")
    assert parse_price("GBP 41.45", "USD") == (Decimal("41.45"), "GBP")  # bare number -> UAH (owner rule)


def test_slug_matches_owner_pattern():
    assert slug("Christmas Staycation") == "Christmas_Staycation"
    assert slug("The Snowball: Warren Buffett and the Business of Life") == "The_Snowball"
    assert slug("Mała apokalipsa") == "Mala_Apokalipsa"


def test_matches_book_filters():
    book = SpikeBook(key="d", title="The Problem of Slavery in the Age of Revolution, 1770-1823", author="David Brion Davis")
    def o(**kw):
        base = dict(site="x", url="u", price=Decimal("1"), currency="USD", condition="Used - Good",
                    title="Problem of Slavery in the Age of Revolution 1770-1823", author="Davis, David Brion")
        base.update(kw)
        return Offer(**base)
    assert matches_book(o(), book)[0]
    assert not matches_book(o(condition="New"), book)[0]
    assert not matches_book(o(format="Kindle Edition"), book)[0]
    assert not matches_book(o(title="The Problem of Slavery in the Age of Emancipation"), book)[0]


def test_title_matches_listing_variants():
    from whatthebook.sites.base import title_matches
    davis = SpikeBook(key="d", title="The Problem of Slavery in the Age of Revolution, 1770-1823", author="David Brion Davis")
    snow = SpikeBook(key="s", title="The Snowball: Warren Buffett and the Business of Life", author="Alice Schroeder")
    assert title_matches("The Problem of Slavery in the Age o..., David Brion Dav", davis)
    assert title_matches("The Snowball\nby Alice Schroeder", snow)
    assert title_matches("The Snowball: Warren Buffett and the - Alice Schroeder, 9780", snow)
    assert not title_matches("The Problem of Slavery in the Age of Emancipation", davis)
    assert not title_matches("Snowball Earth", snow)


def test_title_matches_ebay_author_noise():
    from whatthebook.sites.base import title_matches
    frye = SpikeBook(key="f", title="Anatomy of Criticism: Four Essays", author="Northrop Frye")
    kayser = SpikeBook(key="k", title="Das sprachliche Kunstwerk: Eine Einführung in die Literaturwissenschaft", author="Wolfgang Kayser")
    heer = SpikeBook(key="h", title="Land im Strom der Zeit: Österreich gestern, heute, morgen", author="Friedrich Heer")
    assert title_matches("Anatomy of Criticism, Northrop Frye\nOpens in a new window or tab", frye)
    assert title_matches("Wolfgang Kayser DAS SPRACHLICHE KUNSTWERK eine Einführung in", kayser)
    assert title_matches("Land im Strom der Zeit  |  Friedrich Heer\nOpens in a new window or tab", heer)
    assert not title_matches("The Problem of Slavery in the Age of Revolution, 1770-1823 -", frye)
