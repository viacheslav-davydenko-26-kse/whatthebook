# Roadmap

The riskiest assumptions are tested first, as spikes. Each milestone ends with `/verify M<n>` passing (see `.claude/skills/verify/SKILL.md`), `docs/status.md` updated and a commit.

| # | Milestone | Acceptance criteria |
|---|---|---|
| M0 | **Setup**: docs, CLAUDE.md, .gitignore, initial commit | Committed; no `.local/` content in git |
| M1 ✅ | **Spike: identification.** The pipeline's own method (Lens → Open Library/Google Books → scoring, no LLM) runs live on the 10 ground-truth items, ≤ ~12 Lens queries. | **Proposed bar:** ≥ 8/10 correct author + title + language; ≥ 6/10 correct publisher/edition; 0 high-confidence wrong answers (uncertain ones routed to review count as not wrong); #27+#28 and #39+#40 merged, #48/#56 apart, Mörike split off. Also report captchas met and time per photo. Output in `output/spikes/m1/`. **If it fails: stop and discuss** (Claude adapter ≈ $0.30 for this spike with approval, more review, or tuning). |
| M2 ✅ | **Spike: screenshots.** 3 identified books × 5 sites = 15 attempts | **Proposed bar:** every site has ≥ 1 clean screenshot passing all automatic checks; ≥ 10/15 overall; every screenshot's visible price equals the recorded price; hand-solved captchas counted. Output in `output/spikes/m2/`. |
| M3 ✅ | **Identify all 75 photos**: ingest → lens → candidates → resolve → review queue | ≤ 15 review items; a 10-book random spot-check of auto-accepted books has 0 wrong |
| M4 ✅ | **Offers + capture for all books** | Every filled price has a passing screenshot; blocked sites and items are listed, never silently missing |
| M5 ✅ | **Drive upload + export** (ask before the first upload and before sharing) | Every price cell opens its Drive file; workbook passes golden checks; `ціна середня` empty, `валюта` matches the price cells |
| M6 ✅ | **Hardening** | Resume-after-kill test passes; offline suite green; run guide in docs |

The pass bars for M1 and M2 were approved by the owner on 2026-11-26.

## Future (not in MVP)
- Librarian web app: photograph a book and get prices in real time. Would reuse `stages/` and `models.py`.
- eBay Browse API as a price cross-check (needs a free developer account).
- Claude adapter as a second opinion for review items (paid, needs approval).
