# JARVIS build progress

- Phase 1 complete; Phase 2 Steps 2.1 and 2.2 complete with a live Groq chat check and persistent conversations.
- Phase 2, Step 2.3 complete: permission-aware registry, tool logging, built-in clock and note tools, and approval endpoints.
- Start with `scripts\start.ps1`; use the bearer token from `.env` for protected `/api` routes.
- Added `tzdata` because Windows does not include the IANA timezone database required by `current_time`.
- Known gap: the chat planner does not call registered tools until Step 2.4.
