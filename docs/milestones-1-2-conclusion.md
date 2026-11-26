# Milestones 1–2: conclusion (2026-11-26)

This note summarises everything done so far, what was learned, and what it means for the rest of the build. Detailed numbers are in [spikes/m1-identification.md](spikes/m1-identification.md) and [spikes/m2-screenshots.md](spikes/m2-screenshots.md). Every owner decision is in [decisions.md](decisions.md).

## Verdict

| Milestone | Question it answered | Result |
|---|---|---|
| M0 Setup | — | Plan, docs, `CLAUDE.md`, `.gitignore`; commit `4688fcf` |
| M1 Identification spike | Can a **free** method identify these books from photos? | **Yes for the work, partly for the edition.** Author + title + language: 10/10 dev, 11/11 held-out; 0 confident-wrong after fixes. Commit `c7cdf33` |
| M2 Screenshot spike | Can we get clean, verifiable price screenshots from all 5 sites? | **Yes, narrowly.** 10/15 clean by visual audit, every site at least once, 0 captchas. Commit `14e1961` |

Both spikes passed their owner-approved bars. The riskiest assumptions are now tested: Google Lens works without captchas at this pace, and all five sites can be screenshotted cleanly in a real browser. The pipeline can move on to full runs (M3–M5).

## What was done

### Planning (M0)
- Read the owner's material (Ukrainian notes, plan, `Clark.xlsx` cell by cell, all 75 photos via contact sheets).
- Researched current options with sources: Google Lens automation, vision LLMs, Open Library, Google Books, WorldCat, marketplace APIs, paid SERP APIs, Google Drive service-account limits.
- Asked the owner the design questions in several rounds (see [decisions.md](decisions.md)).
- Wrote the docs set and `CLAUDE.md`; initial commit.

### M1: identification
1. **Probed Google Lens live.** No consent wall, no captcha. Lens returns an **AI Overview** (often with publisher and year), match listings from AbeBooks, eBay, Amazon and ThriftBooks, and real shop URLs containing ISBNs. "Select text" OCR is not reachable, so the AI Overview and match titles replaced OCR.
2. **Built the pipeline:**
   - ingest (hash, EXIF, normalise);
   - Lens in a visible Chromium (SeleniumBase UC/CDP, pacing 25–45 s, captcha pause for a human);
   - claim extraction;
   - Open Library / Google Books candidates;
   - scoring, grouping of photos into books, edition choice, confidence;
   - evaluator;
   - all with a SQLite cache.
3. **Run 1 failed the bar** (4/10 work, 2 confident-wrong, 0/2 sets merged; first reported as 5/10 and 1 before an evaluator fix), even though the Lens evidence held the right work for all 10. The failures were in my text parser, not in Lens.
4. **Compared methods**, at the owner's request:
   - rules-v2 parser on plain Lens;
   - Lens plus a text query ("Add to your search") in **Ukrainian** (the owner's idea) and in **English**;
   - Google **AI Mode** follow-up question;
   - a **Claude Haiku** adapter, built but not run (the owner chose to stay free).

   The text query raised AI-Overview coverage from 9/12 to 12/12 and brought full bibliographic records with ISBNs. **English was chosen** because the Ukrainian answers translate titles. AI Mode found the stray Mörike volume once, then stopped answering (throttled).
5. **Held-out check on 11 unseen photos**, labels confirmed before the run, parser frozen. First score: 10/11 work, 5/8 publisher, **1 confident-wrong** (a language bug: "Belles Lettres" read as French).
6. **Owner-approved fixes:**
   - a language guessed from the title no longer overrides the catalogue;
   - smarter publisher matching (& = and, acronyms);
   - **edition certainty:** Google's overview and ISBNs from Google results count as *one* source, so most rows are flagged "verify edition" instead of claiming a certain year.

   Final: dev 10/10, 8/8 publisher, 5/5 year; held-out 11/11, 7/7, 4/4; 0 confident-wrong on both.

### M2: offers and screenshots
1. **Probed the 5 sites in the real browser.** All load (eBay's Akamai and ThriftBooks' WAF don't block a real browser). Every site detected **Ukraine** as the delivery address.
2. **Ship-to finding:** with Ukraine, AbeBooks had 0 of 55 used listings that ship there and eBay showed 0 results for all 3 books. The owner chose **"ignore shipping"**: the cheapest used offer counts whether or not it ships to Ukraine, and shipping cost is never included.
3. **Built 5 site modules** (search, offer parsing, item page) plus generic page cleaning, automatic checks and JPEG capture named `<Title>-<Site>-<n>.jpg`, with the checked price outlined in red.
4. **Ran the spike 5 times** and audited every screenshot by eye after each run. The visual audit caught problems the automatic checks missed:

   | Problem found by eye | Fix |
   |---|---|
   | eBay cover image hidden by an ad rule | hide other-items sections by heading instead |
   | Amazon took the buy-box price when the all-offers panel didn't open (a cheaper offer was on the page) | open the panel via its link or fail; never use the buy box |
   | ThriftBooks outlined one price while another condition was selected | click the real radio button and verify the selection |
   | ThriftBooks redirected the ISBN search to **another edition** | new check: the book's ISBN must appear on the page |
   | A generic "Close" click closed Amazon's offers panel | removed "Close" from the popup-dismiss list |
   | A network drop was recorded as "no offers" | Chromium error pages now raise and retry, never "none" |

5. **Official run 5:** AbeBooks 3/3, Amazon 2/3 (3/3 after the "Close" fix), eBay 3/3, World of Books 1/3, ThriftBooks 1/3. The non-passes are 3 legitimate "no used offer" and 1 wrong edition that was rejected, not published.

## Key lessons

1. **The work is easy; the edition is hard.** Without the copyright page, Google guesses the edition from the cover, often naming a reprint. The pipeline must say "verify edition" rather than pretend. Pinning the edition by ISBN on the sites (M2) works well where an ISBN is known.
2. **Visual review is essential.** Automatic checks proved the shown price equals the recorded price. They did not prove it was the cheapest, the right edition, or that the cover was visible. Every M2 run had defects that only the eye caught. The QA contact sheet must stay part of every run.
3. **Fail loudly, never silently.** A network error or a missing panel must become an error and a retry, never "no offers" or a fallback price.
4. **Free methods are viable at this scale.** 0 captchas in roughly 75 Lens searches and about 120 shop page loads, with polite pacing in a visible, persistent browser profile.
5. **Keep labels honest.** Two of my own proposed labels (#48, #60) may name the wrong edition. The owner couldn't check, so those fields are not scored.

## Open issues carried forward

| Issue | Where it matters | Plan |
|---|---|---|
| ThriftBooks can't reliably pin an edition (ISBN redirect) | M4 | use the edition id (`item/?edition=`) or "See all editions" |
| "Cheapest" is not machine-verified (Amazon panel sorted by price + delivery and lazy-loaded; eBay first page only) | M4 | load more pages, sort by item price, and keep the QA contact sheet |
| World of Books and ThriftBooks have few usable used offers | M4 | expected; rows get fewer than 3 prices with a note |
| Stray volumes in spine photos (Mörike) are invisible to Lens | M3 | spine and set photos always go to human review |
| Google Books keyless quota exhausted | M3 | optional free API key (needs the Google Cloud project that M5 needs anyway) |
| Lens shop links (≥3 target sites for 10/12 photos) not yet used | M4 | use them as leads before site search |
| eBay's browser-profile location is "United States" (set by a probe) | M4 | consistent with "ignore shipping"; documented |

## Next: M3

Identify all 75 photos: Lens with the English query, then the rules parser, then Open Library, then the review queue. Acceptance: ≤ 15 review items, and a random spot-check of 10 auto-accepted books has 0 wrong. See [roadmap.md](roadmap.md) and [status.md](status.md).
