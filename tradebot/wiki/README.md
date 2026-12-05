# Tradebot application wiki

Source review: 2026-12-05. This is a repository-local wiki, not a published hosting-service wiki. It describes the checked-in code, not verified production readiness. Start with [project conventions](../AGENTS.md).

## Current state

- Backend: Python/FastAPI only. Java/Spring Boot source, Maven configuration and generated output were removed with approval; Python legacy-data compatibility and Alembic safeguards remain.
- Database: PostgreSQL is required for normal startup. SQLite is test-only; no SQLite demo/runtime mode was approved or implemented. See [database support](database.md).
- Latest recorded cleanup checks: 74 Python tests, seven frontend tests, Ruff and pip check passed. The frontend production build remains unverified because dependencies were absent and installation was declined.
- Real PostgreSQL, broker/provider and application browser end-to-end verification remain separate gates. Documentation refreshes do not execute those integrations.

## Application guide

| Page | Contents |
| --- | --- |
| [Application functionality (HTML)](functionality.html) | User journeys, screens, feature inputs/results, prerequisites and implementation boundaries |
| [Architecture](architecture.md) | Application inventory, process boundaries, persistence and data flows |
| [Visual architecture (HTML)](../architecture-diagram/index.html) | Offline system overview and workflows; CDN-powered interactive diagrams, themes and zoom |
| [Backend and API](backend.md) | Services, route groups and security boundaries |
| [Frontend](frontend.md) | Dashboard structure, session lifecycle and SSE |
| [Research](research.md) | Historical datasets, backtests, optimization and queue behavior |
| [Execution and risk](execution.md) | Intent lifecycle, paper/live distinctions and known limitations |
| [Operations](operations.md) | Local setup, migrations, workers and troubleshooting |
| [Startup guide (HTML)](startup.html) | Readable offline Windows startup checklist, commands, environment settings and optional workers |
| [Database support](database.md) | PostgreSQL requirement, local hosting options, SQLite test boundaries and future-port considerations |
| [Verification and gaps](verification.md) | Test map, commands and unresolved integration/documentation gaps |

## Repository skills

Invoke these by name in Devin or Claude Code; definitions are repository-local and do not grant extra tool permissions or start subagents. Canonical workflows live in `.devin/skills/`. Claude Code discovers thin entry points under `.claude/skills/` that instruct it to read the canonical workflow, avoiding duplicated procedures.

| Skill | Use for |
| --- | --- |
| [tradebot-backend](../.devin/skills/tradebot-backend/SKILL.md) | Python API, accounts, sessions and contract changes |
| [tradebot-frontend](../.devin/skills/tradebot-frontend/SKILL.md) | Angular forms, signals, typed client and SSE |
| [tradebot-research](../.devin/skills/tradebot-research/SKILL.md) | Data validation, simulation and leakage-safe studies |
| [tradebot-execution-review](../.devin/skills/tradebot-execution-review/SKILL.md) | Mocked execution, reconciliation and risk review |
| [tradebot-operations](../.devin/skills/tradebot-operations/SKILL.md) | Environment diagnosis, migrations and verification |

## Claude Code setup

Open Claude Code in this repository. The root [CLAUDE.md](../CLAUDE.md) imports [AGENTS.md](../AGENTS.md) so project conventions stay shared. The five skills above are available as `/tradebot-backend`, `/tradebot-frontend`, `/tradebot-research`, `/tradebot-execution-review` and `/tradebot-operations`. For example, invoke `/tradebot-frontend` followed by the dashboard task.

If an existing session does not show the new skills, start a fresh session in this directory and inspect the slash-command menu. No global installation, settings changes, symlinks or extra permissions are required by these repository files. Claude skill bodies use explicit file-reading instructions, not unsupported automatic `@` imports inside SKILL.md files. Update canonical workflows in `.devin/skills/`; keep wrapper names/descriptions aligned when changing metadata.

Compatibility files and links are statically checked; actual Claude Code discovery and invocation still require a local Claude Code session.

## Reading the evidence

Source implementations and tests take precedence over stale prose, including old module docstrings. The root README contains contradictory execution statements; see the [tracked gaps](verification.md). Automated tests use mocks/SQLite and are not proof of real broker or PostgreSQL behavior. No live activation, order, external notification, migration or system installation is part of this wiki creation.

When maintaining this wiki, update source links and operational facts with the affected feature. Record which checks actually ran, distinguish historical results from new verification, and never include credentials or sensitive callback URLs.
