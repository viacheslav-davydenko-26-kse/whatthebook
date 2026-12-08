# Agents

Instructions for any AI agent working in this repo (Claude Code, Codex, Cursor, others).

1. Read `CLAUDE.md`: commands and **hard rules** (ask before paid APIs, accounts, Drive uploads or sharing;
   never fabricate a price; never commit `.local/`, `.env`, `work/`, `output/`, `inbox/`, `reports/`).
2. Follow the workflow skills in `.claude/skills/`. Each is a plain Markdown file (`SKILL.md`); if your
   tool doesn't load skills, open and follow the file by hand:

| When | File |
|---|---|
| Start of a session, lost context | `.claude/skills/wtb-start/SKILL.md` |
| Run a batch of photos through the pipeline | `.claude/skills/wtb-run-batch/SKILL.md` |
| A result is wrong, blocked or fails a check | `.claude/skills/wtb-fix-result/SKILL.md` |
| Change or repair a shop module | `.claude/skills/wtb-site-change/SKILL.md` |
| Any code change | `.claude/skills/wtb-change-code/SKILL.md` |
| Declare a milestone done | `.claude/skills/verify/SKILL.md` |
| End of a session | `.claude/skills/wtb-handoff/SKILL.md` |

3. State lives in the repo, not in your memory: `docs/status.md` (progress, next step), `uv run wtb status <batch>`
   (where a batch stands), `docs/decisions.md` (what the owner decided).
