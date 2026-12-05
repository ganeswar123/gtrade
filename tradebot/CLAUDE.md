# Tradebot guidance for Claude Code

@AGENTS.md

## Shared wiki and workflows

- Start with `wiki/README.md`; consult `wiki/verification.md` for known source/contract gaps and unverified integration gates.
- Claude Code skill entry points live in `.claude/skills/`. Their full canonical workflows live in `.devin/skills/`; read the referenced canonical SKILL.md before acting. Resolve all application paths in those workflows relative to the repository root.
- Available skills: `/tradebot-backend`, `/tradebot-frontend`, `/tradebot-research`, `/tradebot-execution-review`, `/tradebot-operations`.
- Maintain workflow instructions in `.devin/skills/` rather than duplicating them in the Claude entry points. Keep each entry point's name, description and canonical link aligned when changing skill metadata.
- These workflows run inline and grant no additional permissions. Do not launch subagents unless the user explicitly requests them.
- Do not activate trading, place real orders, send external notifications, run migrations or change broker configuration without specific operator approval. `--once` is not a dry run.
