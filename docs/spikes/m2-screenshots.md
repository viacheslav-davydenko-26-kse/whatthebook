# M2 screenshot spike: report (2026-11-26)

**Setup:** 3 books identified in M1, edition pinned by ISBN (Davis, OUP 1999; Schroeder, Bantam 2008; Hanley, Princeton 2019) × 5 sites = 15 attempts, one visible Chromium. Ship-to: browser location as detected (Ukraine), **shipping ignored** (owner decision). Cheapest qualifying **used** offer per site; e-books, new copies and other titles rejected. Screenshot named `<Title>-<Site>-<n>.jpg`; the checked price is outlined in red (annotation only).

**Automatic checks per screenshot:** price in viewport equals the recorded price · title in view · site logo in view · no floating overlay or dialog · no captcha · **the book's ISBN appears on the page** (added after the visual audit caught a wrong edition).

## Result, official run (run 5), plus one verified fix

| Site | Davis | Snowball | Hanley | Clean by eye |
|---|---|---|---|---|
| AbeBooks | ✅ US$ 7.98 (Used–Good) | ✅ US$ 2.26 | ✅ US$ 5.42 | 3/3 |
| Amazon | ✅ $24.95 (Used–Very Good) | ⚠️ run 5 weak (panel closed by a generic "Close" click) → ✅ $3.05 after fix (run5-fix) | ✅ $5.99 | 2/3 in run 5 (3/3 after fix) |
| eBay | ✅ US $10.61 | ✅ US $4.25 | ✅ US $7.61 | 3/3 |
| World of Books | none (new copies only) | ✅ £22.00 (Very Good) | none (no results) | 1/3 |
| ThriftBooks | ❌ wrong edition (ISBN 0801491568), **caught by the ISBN check** | ✅ $5.99 (Acceptable) | none (all used conditions out of stock) | 1/3 |

| Bar (approved) | Result |
|---|---|
| Every site ≥ 1 clean screenshot | ✅ (AbeBooks 3, Amazon 2, eBay 3, WoB 1, ThriftBooks 1) |
| ≥ 10/15 overall | ✅ **10/15** by visual audit (11/15 by automatic checks) |
| Visible price = recorded price | ✅ every pass |
| Hand-solved captchas | 0 (no captcha in ~120 page loads) |

**Verdict: passes, narrowly.** The 4 non-passes: 3 legitimate "no offer" + 1 wrong edition that was rejected rather than published.

## What the visual audit caught that automatic checks didn't (all fixed)
1. eBay: an ad-hiding rule also hid the product cover → hide by section heading instead.
2. Amazon: the all-offers panel sometimes didn't open; the buy-box price ($48.60) was taken although "from $11.65" was on the page → never fall back to the buy box; open the panel via its link or fail.
3. ThriftBooks: the cheapest condition was outlined while another condition was selected (two prices) → click the actual radio button and verify the selection.
4. ThriftBooks: ISBN search redirected to **another edition** of the same work → new ISBN-on-page check (fails such pages); switch to the ISBN's own offer URL.
5. Amazon: a generic "Close" click closed the panel being screenshotted → removed "Close" from the popup-dismiss list.
6. A network drop (ERR_INTERNET_DISCONNECTED) had been recorded as "no offers" → Chromium error pages now raise and retry; never "none".

## Open issues / risks
- **ThriftBooks edition pinning** is unreliable: the ISBN redirect sometimes lands on another edition, and switching via the offer URL didn't hold for Davis. Needs the edition id (`item/?edition=`) or the "See all editions" page (M4).
- **"Cheapest" isn't machine-verified.** Checks prove the shown price equals the recorded price, not that no cheaper qualifying offer exists. Amazon's panel is sorted by price + delivery and lazy-loads (3 scrolls); eBay only the first results page. The QA contact sheet is the safeguard.
- **World of Books** rarely has a used copy of these titles (1/3); ThriftBooks stock is thin (1 of 3 usable).
- eBay's delivery location in the browser profile is now "United States" (set by a probe URL). Consistent with "ignore shipping"; recorded here.
- Lens shop links (M1) are not used yet; site search was enough here.

## Files
- `output/spikes/m2/run5/`: 12 JPEGs + `checks.csv` (official run) · `output/spikes/m2/run5-fix/`: Amazon Snowball after the fix
- earlier runs `run1`–`run4` (kept for the audit trail) · raw HTML of every search/item page in `work/raw/sites/`
