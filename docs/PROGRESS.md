# JARVIS build progress

- Phase 1 complete: local backend, SQLite database, health check, token protection, and launcher verified.
- Phase 2, Step 2.1 complete: shared OpenAI-compatible provider layer with rate handling, retries, and usage logging.
- Phase 2, Step 2.2 complete: authenticated chat, persistent conversations, history endpoints, and bounded prompt history.
- `POST /api/chat` passed a live two-turn memory check; all nine backend tests pass.
- Known gap: tool calls are not available until Step 2.3.
