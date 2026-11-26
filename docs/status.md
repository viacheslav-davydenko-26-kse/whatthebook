# Status

Update this file at the end of every work session and milestone. A new session starts here.

**Last updated:** 2026-11-26

| Milestone | State | Notes |
|---|---|---|
| M0 Setup | done | initial commit 4688fcf |
| M1 Spike: identification | **done** (2026-11-26) | Free method: Lens + English text query + rules-v2 parser + Open Library. Dev 10/10, held-out 11/11 work; 0 confident-wrong after fixes; re-verified 2026-11-26 after the evaluator and title-alternative fixes (same numbers); edition is Google's guess → most rows flagged "verify edition". Report: docs/spikes/m1-identification.md |
| M2 Spike: screenshots | **done** (2026-11-26) | Run 5: 10/15 clean by visual audit (11/15 automatic); every site ≥1; 0 captchas. Fixed 6 issues found by the visual audit (incl. a wrong-edition page, now caught by an ISBN-on-page check). Open: ThriftBooks edition pinning; 'cheapest' not machine-verified. Report: docs/spikes/m2-screenshots.md |
| M3 Identify all | **done** (2026-11-26) | 75/75 photos → 72 books: 2 auto, 65 auto_flagged, 5 review (bar ≤ 15); spot-check 10/10 right; 1 captcha. Fixed: silent empty Lens page, unknown language, anthology author. Report: docs/milestones/m3-identify-all.md |
| M4 Offers + capture | not started | |
| M5 Drive + export | not started | needs a Google Cloud project + OAuth client (owner has none yet) |
| M6 Hardening | not started | |

Summary of M1–M2: [milestones-1-2-conclusion.md](milestones-1-2-conclusion.md).

## Open items for the owner
- Approve the M2 pass bar in [roadmap.md](roadmap.md).
- Optional: free GOOGLE_BOOKS_API_KEY (needs a Google Cloud project; the same project is needed for Drive at M5).
- Optional: Open Library contact email in `config.toml`.
- Photos #48 and #60: which edition is physically owned is unknown (not scored).
- Review queue: 5 books in `work/review.xlsx` (M3).

## Next step
Owner: fill in the 5 rows of `work/review.xlsx` (action accept / override / reject / add; add the Mörike volume from the Heine photo) and run `uv run wtb review import`. Then M4: offers + capture for every accepted / auto / auto_flagged book (open issues in milestones-1-2-conclusion.md: ThriftBooks edition pinning, "cheapest" check, Lens shop links as leads).
