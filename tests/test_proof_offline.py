"""Offline tests for the proof sheet's independent checks (no OCR model needed)."""

import numpy as np

from whatthebook.stages.proof import cents, find_outline, price_numbers, title_found


def test_price_numbers_and_cents():
    assert cents("10.00") == "1000" and cents("3.38") == "338"
    assert "1000" in price_numbers("$10 00")  # Amazon's superscript cents
    assert "1000" in price_numbers("$1000")
    assert "338" in price_numbers("Current price: US$ 3.38")
    assert "1900" in price_numbers("-5% £19.00")
    assert "1250" in price_numbers("12,50 €")
    assert "1000" not in price_numbers("US $100.00")  # never a substring match
    assert "910" in price_numbers("US $9.10 Condition: Very Good")


def test_title_found():
    assert title_found("Wild Problems: A Guide to the Decisions That Define Us", "Wild Problems by Russ Roberts") == 1.0
    assert title_found("Old South, New South: Revolutions", "Brand new book about something") < 0.6


def test_find_outline_ignores_red_logos():
    img = np.full((400, 800, 3), 255, np.uint8)
    img[50:90, 40:80] = (0, 0, 221)  # a solid red logo (BGR)
    img[200:203, 300:420] = img[257:260, 300:420] = (0, 0, 221)  # 3 px outline, 120 x 60
    img[200:260, 300:303] = img[200:260, 417:420] = (0, 0, 221)
    x, y, w, h = find_outline(img)
    assert (abs(x - 303) <= 2, abs(y - 203) <= 2, abs(w - 114) <= 3, abs(h - 54) <= 3) == (True,) * 4
    assert find_outline(np.full((100, 100, 3), 255, np.uint8)) is None
