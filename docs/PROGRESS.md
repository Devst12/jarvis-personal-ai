# JARVIS build progress

- Phase 1 complete: local backend, SQLite database, health check, token protection, and launcher verified.
- Phase 2, Step 2.1 implementation: compatible LLM client, retry/rate handling, usage logging, and mocked tests added.
- Run `python scripts/try_llm.py` from the project root after configuring provider URL, API key, and model names in `.env`.
- Live provider verification remains pending because no provider API key is configured.