# JARVIS project rules

Personal autonomous assistant for one user on a Windows laptop (8 GB RAM, no GPU).
Read this file before every task. Do only the task you are given.

## Stack (do not change without asking)
Python 3.12, FastAPI, SQLAlchemy 2.0, SQLite (WAL), APScheduler 3.x, python-telegram-bot (long polling), httpx, feedparser, trafilatura, rapidfuzz, pydantic-settings, pytest. Dashboard: Next.js + Tailwind (Phase 8).
LLM access goes through ONE OpenAI-compatible client in brain/llm.py; provider, base URL, model and key come from .env.

## Hard rules
- No Docker, Redis, Celery, Postgres, local LLMs or vector databases unless the task says so.
- Do not add a dependency without listing it in backend/requirements.txt and saying why in your summary.
- Secrets only in .env (git-ignored). Never log or print keys, tokens or full request headers.
- Every outbound HTTP call: httpx, timeout set, max 2 retries with backoff, max 5 concurrent.
- Every tool is registered in tools/registry.py with a name, description, JSON schema and permission level 1-4 (1 read, 2 organize, 3 execute, 4 sensitive). Level 4 requires user approval. Agents may only call registered tools.
- Use pathlib and relative paths from the project root. Code must run on Windows PowerShell.
- Type hints everywhere, small modules, no file over ~300 lines, no global mutable state outside db/config.
- Add pytest tests for new logic. Tests must not call real external APIs; mock them.
- Log tool executions and task runs to the database and to data/logs/jarvis.log (rotating).
- Keep idle memory low: no background threads or polling loops unless the task asks for them.

## Workflow
- Treat one complete phase in the approved build guide as the default unit of development. When the user asks to continue, do the next step, or do the next phase, finish every unfinished step in the current phase and verify its phase-level acceptance criteria before stopping.
- Do not stop after one step when the user asked for a phase. Do not start work in the following phase without the user's next request.
- Complete only one numbered step when the user explicitly limits the request to that step or asks not to finish the phase.
- Read the guide for that phase, follow its technical requirements, and keep implementation within that phase. The user's direct instructions take precedence over the guide.
- When the requested unit is complete: run the backend tests, then add 3-5 lines to docs/PROGRESS.md describing what changed, how to use it, test results, and known gaps.
- If a requirement is unclear or an API behaves differently than expected, stop and say so instead of guessing.
