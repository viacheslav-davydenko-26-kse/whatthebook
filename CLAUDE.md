# WhatTheBook

WhatTheBook turns a folder of photos of physical books into an Excel catalogue: author, title, year, quantity and up to 3 used-copy prices from AbeBooks, Amazon, eBay, World of Books and ThriftBooks. Every price links to a screenshot on Google Drive that shows that price. Identification uses Google Lens in a visible Chromium (SeleniumBase), then free Open Library and Google Books lookups, then deterministic scoring, with a human review queue for uncertain matches. The pipeline is a local, resumable batch job; each stage caches to `work/state.db` (shared, never opened by hand). Every file of a batch lives in `batches/<batch>/` (`photos/`, `1-identify/`, `2-capture/`, `3-report/`, `logs/`, `index.html`, `README.md`; see `src/whatthebook/layout.py`); `output/` only holds the pre-batch single-stage commands and spikes. Source material (Ukrainian notes, sample photos, the reference workbook) lives in `.local/`. It is never committed. Talk, code and docs are in English; the workbook headers are Ukrainian.

## Commands
```bash
uv sync                          # install
uv run pytest                    # offline tests (default)
uv run pytest -m live            # live tests: hit real sites, opt-in only
uv run wtb identify|capture <batch>          # batch flow on batches/<batch>/photos/; gates: wtb confirm identify|capture <batch>
uv run wtb status <batch>        # gates + next command, rewrites batches/<batch>/README.md; wtb batch adopt NAME --from DIR; wtb batch migrate
uv run wtb report <batch>        # batches/<batch>/3-report/<batch>_<date>/ + .zip (relative links); wtb confirm report; wtb report-check DIR
uv run wtb publish <batch>       # Drive folder <batch>_<date>/: screenshots/ + table-online.xlsx, folder shared by link; asks first
uv run wtb run <photos_dir>      # stages 0-4 (ingest, Lens, resolve, review queue); resumable
uv run wtb ingest|lens|resolve <photos_dir>  # one identification stage (lens --redo; resolve --offline)
uv run wtb review export|import  # human review queue (work/review.xlsx)
uv run wtb offers [--book ID]    # stages 5-6 (live, resumable); a batch's book is captured into its batch folder
uv run wtb offers-report [--batch B]  # rebuild the offers reports + index.html offline
uv run wtb offers-exception ID SITE --reason ...  # reject an audited price
uv run wtb upload [--limit N]    # stage 7: priced screenshots -> shared Drive folder via rclone, shared by link (asks once)
uv run wtb export                # stage 8: output/catalogue.xlsx, then re-checks every price cell and link
uv run wtb index [--batch B]     # index.html: book -> photo -> attempts -> screenshots -> raw pages
uv run wtb proof build|import    # proof.xlsx: every price link -> its screenshot, OCR-checked; owner verdicts
uv run wtb qa sample [--batch B]  # contact sheets of random screenshots
uv run wtb eval-identify <photos_dir> --offline  # accuracy against tests/groundtruth.yaml
WTB_WORK_DIR=<dir> uv run wtb ...  # scratch work/ cache (tests, resume checks)
```
End-to-end order, checks and resume rules: docs/run-guide.md.

## Hard rules
- **Ask the owner before:** any paid API call (Claude adapter included), creating accounts, the first Drive upload, and any change to Drive sharing.
- **Prices:**
  - never fabricate or estimate a price;
  - a price cell must equal the price visible in its screenshot;
  - an empty cell with a note beats a wrong-edition price.
- **Rows:** a different language, translation or edition is a different book; never merge.
- **Offers:** used copies only. No Kindle, e-book or audio offers.
- **Captchas:** no automated solving and no proxy rotation; pause for a human. Keep per-domain pacing from `config.toml`.
- **Never commit** `.local/`, `.env`, credentials, tokens, `.browser-profile/`, `work/` or `output/`.
- **Tests:** stay offline; record fixtures, don't hit live sites in default runs.
- **Workflow:** a milestone is done only after `/verify M<n>` passes (`.claude/skills/verify/`); then update `docs/status.md` and commit via the `commit` skill (Conventional Commits). Stop and report when results contradict the plan.

## Workflow skills (`.claude/skills/`)
New session or lost context: `/wtb-start` first. Then `/wtb-run-batch`, `/wtb-fix-result`, `/wtb-site-change`, `/wtb-change-code`, `/verify M<n>`; end every session with `/wtb-handoff`.

## Docs (read on demand)
- `docs/status.md`: **read first**; milestone progress, open items, next step.
- `docs/run-guide.md`: how to run the whole pipeline, stop and resume it, troubleshoot.
- `docs/milestones-1-2-conclusion.md`: what was done and learned in M1–M2, open issues; read before M3+.
- `docs/spikes/`: full M1/M2 spike reports with numbers and audit findings.
- `docs/milestones/`: M3+ milestone reports (`m3-identify-all.md` … `m6-hardening.md`, `m7-batches-gates.md`, `m8-report.md`, `m9-publish.md`).
- `docs/overview.md`: goal, scope, key rules from the owner's notes.
- `docs/decisions.md`: owner's answers, rejected alternatives, sources. Read before changing approach.
- `docs/architecture.md`: stages, caching and resume, browser pacing, captcha handling, package layout.
- `docs/data-model.md`: pydantic models and the workbook layout.
- `docs/stages/identification.md`: ingest, Lens, candidates, scoring, grouping, review.
- `docs/stages/offers-capture.md`: offer search and filtering, screenshot cleaning and checks.
- `docs/stages/upload-export.md`: Drive upload (rclone) and the Excel writer.
- `docs/sites.md`: per-site storefronts, protection seen, selectors.
- `docs/testing.md`: test strategy, ground-truth sets (dev + held-out, owner-confirmed).
- `docs/roadmap.md`: milestones and pass bars.
