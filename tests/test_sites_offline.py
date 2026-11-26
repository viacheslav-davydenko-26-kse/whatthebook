from decimal import Decimal

from whatthebook.sites.base import Offer, SpikeBook, matches_book, parse_price
from whatthebook.stages.capture import slug


def test_parse_price():
    assert parse_price("US$ 7.98") == (Decimal("7.98"), "USD")
    assert parse_price("£45.99") == (Decimal("45.99"), "GBP")
    assert parse_price("$24\n95") == (Decimal("24.95"), "USD")  # Amazon whole/fraction split
    assert parse_price("$1,234.50") == (Decimal("1234.50"), "USD")
    assert parse_price("816", "UAH") == (Decimal("816.00"), "UAH")  # bare number -> UAH (owner rule)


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
