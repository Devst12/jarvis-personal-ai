# JARVIS build progress

- Phase 1 complete; Phase 2 Steps 2.1 and 2.2 complete with live provider and conversation-history checks.
- Phase 2, Steps 2.3 and 2.4 complete: registered tools, approval controls, and planner execution with per-message metadata.
- Phase 2, Step 2.5 complete: FTS5 memory, CRUD/search endpoints, explicit memory tools, and relevant-memory chat context.
- The restart memory check succeeded: JARVIS remembered the Next.js preference; all 20 backend tests pass.
- Run with `scripts\start.ps1`; memory is saved only on an explicit request or a `memory_add` tool call. `tzdata` supports IANA zones on Windows.
