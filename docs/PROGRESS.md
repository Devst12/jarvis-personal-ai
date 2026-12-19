# JARVIS build progress

- Phase 1, Step 1.1 complete: project rules, Windows setup, configuration, and ignored local secrets are in place.
- Phase 1, Step 1.2 complete: SQLite WAL database and all initial models are implemented and tested.
- Phase 1, Step 1.3 complete: authenticated localhost API, health check, rotating logs, and PowerShell launcher are implemented.
- Run `scripts\start.ps1` from PowerShell; the backend listens only on `127.0.0.1:8000`.
