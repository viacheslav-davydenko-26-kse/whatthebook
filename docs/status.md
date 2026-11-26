# Status

Update this file at the end of every work session and milestone. A new session starts here.

**Last updated:** 2026-11-26

| Milestone | State | Notes |
|---|---|---|
| M0 Setup | done | initial commit 4688fcf |
| M1 Spike: identification | **done** (2026-11-26) | Free method: Lens + English text query + rules-v2 parser + Open Library. Dev 10/10, held-out 11/11 work; 0 confident-wrong after fixes; edition is Google's guess → most rows flagged "verify edition". Report: docs/spikes/m1-identification.md |
| M2 Spike: screenshots | next | Use Lens shop links as leads (10/12 photos have ≥3 target sites; never World of Books), else site search | |
| M3 Identify all | not started | |
| M4 Offers + capture | not started | |
| M5 Drive + export | not started | needs a Google Cloud project + OAuth client (owner has none yet) |
| M6 Hardening | not started | |

## Open items for the owner
- Approve the M2 pass bar in [roadmap.md](roadmap.md).
- Optional: free GOOGLE_BOOKS_API_KEY (needs a Google Cloud project; the same project is needed for Drive at M5).
- Optional: Open Library contact email in `config.toml`.
- Photos #48 and #60: which edition is physically owned is unknown (not scored).

## Next step
M2: 3 identified books × 5 sites; offers from Lens links (checked) or site search; clean screenshots with DOM checks. Report under output/spikes/m2/ and docs/spikes/.
