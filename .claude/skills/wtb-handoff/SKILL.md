---
name: wtb-handoff
description: Leave WhatTheBook in a state the next agent (or you after a context reset) can pick up cold — update docs/status.md with real numbers and the next step, record owner decisions and new gotchas in docs, check the repo is clean, and commit. Use at the end of every work session, after a batch step or fix completes, before the context is summarised, or when the owner says "wrap up", "save progress" or "handoff".
---

# /wtb-handoff — write down what the next session needs

The next agent starts with `/wtb-start` and reads `docs/status.md` first. Anything not written in the
repo is lost (memory is per-machine; conversations end).

## 1. Collect facts (don't rely on what you remember)

```bash
git status --short && git log --oneline | head -10
uv run wtb batch list
uv run wtb status <each batch you touched>
uv run pytest -q 2>&1 | tail -3
```

Plus the counts of anything you ran (from `batches/<batch>/1-identify/summary.json` and `2-capture/summary.json`, the command's last lines,
`batches/<batch>/logs/`).

## 2. Update `docs/status.md`
- `**Last updated:**` = today's date (absolute, YYYY-MM-DD).
- Batches in progress: one line each — name, photos/books, which gates are done, the exact next
  command and **who** runs it (owner for gates and publish prompts).
- What changed this session in 1–3 lines with real numbers (priced / no offers / exceptions, captchas,
  tests passed). Milestone rows change only via `/verify`.
- "Open items for the owner": add new questions, remove answered ones.
- "Next step": one concrete next action.
- Keep it short; details belong in the milestone or stage docs.

## 3. Record the rest where it belongs
- Owner answers / choices → `docs/decisions.md` (date, the decision, why).
- Changed commands or options → `docs/run-guide.md` and the `CLAUDE.md` commands block.
- Site quirks → `docs/sites.md`; pipeline behaviour → `docs/stages/*.md`.
- A new workflow lesson that any agent needs → the matching `.claude/skills/wtb-*/SKILL.md`.

## 4. Check and commit
- `uv run pytest` green; `git status` shows nothing from `.local/`, `.env`, `work/`, `output/`,
  `batches/`, browser profiles, tokens.
- Commit via the `commit` skill (`docs(status): …` for doc-only updates). Don't push unless asked.

## 5. Tell the owner
Two to five lines: what is done, what is running or pending, the next command and who runs it, and any
question waiting for them.
