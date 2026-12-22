# JARVIS build progress

- Phase 1 complete; Phase 2 Steps 2.1 and 2.2 complete with live provider and conversation-history checks.
- Phase 2, Steps 2.3 and 2.4 complete: registered tools, approval controls, and planner execution with per-message metadata.
- Phase 2, Step 2.5 complete: FTS5 memory, CRUD/search endpoints, explicit memory tools, and relevant-memory chat context.
- The restart memory check succeeded: JARVIS remembered the Next.js preference; all 20 backend tests pass.
- Run with `scripts\start.ps1`; memory is saved only on an explicit request or a `memory_add` tool call. `tzdata` supports IANA zones on Windows.
- Phase 3 Step 3.1 complete: added 21 verified RSS feeds across all seven categories, with concurrent fetching, retry limits, conditional requests, three-day filtering, and per-feed error tracking.
- Added the registered `collect_news` tool and `scripts\validate_feeds.py`; run validation with `.venv\Scripts\python.exe scripts\validate_feeds.py` and collection with `.venv\Scripts\python.exe scripts\collect_news.py`.
- First live collection stored 353 recent articles; all 21 feeds validated and no collection feeds failed.
- Added mocked coverage for old story filtering, failure isolation, ETag storage, and HTTP 304 handling; all 22 backend tests pass. Next: Phase 3 Step 3.2.
- Phase 3 Step 3.2 complete: added normalized URL matching, rapidfuzz title clustering, canonical links, per-cluster source counts, and a 30-day body cleanup function.
- Run `.venv\Scripts\python.exe scripts\collect_news.py` to collect and view duplicate counts; duplicate matching compares only articles from the previous three days.
- Added `rapidfuzz` to `backend/requirements.txt` for token-set title similarity; old body cleanup retains each article title, URL, and summary.
- Mocked tests cover URL normalization, duplicate clustering, cleanup retention, and the existing feed failure/ETag cases. Next: Phase 3 Step 3.3.
- A subsequent live collection checked all 21 feeds with zero failures and reported 168 repeated articles skipped, confirming deduplication across runs.
- Phase 3 Step 3.3 complete: ranks by cluster size, feed weight, configured keyword boosts, and recency; scores the top 10 per category in strict JSON batches using the fast model.
- Summaries include a 1-5 importance and reason; provider or JSON failures retain a feed-summary fallback. Full article text is fetched with httpx and trafilatura only for importance 4-5.
- Run `.venv\Scripts\python.exe scripts\collect_news.py` to collect, score, summarize, and fetch selected article text; no dependency was added in this step.
- Mocked tests cover valid and invalid model responses plus high-importance page extraction. Live run scored 70 articles, used 20 fallbacks, and extracted 22 article bodies; provider errors remain a known gap.
- Phase 3 Step 3.4 complete: added daily Markdown briefings with top-three and category sections, publication dates, source links, and collection stats; files are saved under `data/reports/`.
- Added authenticated collection, news search, and briefing run/list/detail endpoints; registered the read-only `get_briefing` tool.
- Run collection with `.venv\Scripts\python.exe scripts\collect_news.py`; build a briefing with `POST /api/briefings/run` or read the latest with `get_briefing`.
- Mocked API tests pass. The live briefing saved 356 article stats and a 3,456-character Telegram version for 2026-12-19; full suite: 31 passed.
- Phase 4 Step 4.1 implemented: added the `python-telegram-bot` long-polling service, `/start`, `/help`, `/status`, 4,000-character message splitting, and chat-id owner filtering.
- The bot starts and stops inside the FastAPI lifespan; an empty Telegram token leaves the API available. Added `python-telegram-bot>=22,<23` for the guide-required Telegram client.
- Run `scripts\start.ps1`; when configured, send `/start` to the bot, set its returned chat id as `TELEGRAM_ALLOWED_CHAT_ID`, restart, then use `/status`.
- All 38 backend tests pass, including mocked disabled startup, owner filtering, chat-id enrollment, polling handler setup, and message splitting. Live `/status` and second-account checks await Telegram credentials.
- Phase 4 Step 4.2 complete: non-command Telegram messages use the existing `/api/chat` pipeline with source `telegram`, typing status, and a conversation id persisted per local day.
- Added `/brief`, `/news <category>`, `/remember`, `/search_memory`, `/tasks` placeholder, and `/new`; replies escape MarkdownV2 and fall back to plain text if Telegram rejects formatting.
- Run with `scripts\start.ps1`; all commands remain owner-gated by the Step 4.1 chat filter. No dependency was added in this step.
- Mocked tests cover daily conversation persistence, new conversations, memory commands, briefing/news/tasks commands, and chat handoff; all 42 backend tests pass. Live use awaits Telegram credentials.

- Phase 4 Step 4.3 complete: added persisted low/normal/high notifications, quiet-hour queuing (23:00?06:00 Asia/Kathmandu by default), and urgent sound-enabled delivery.
- Level 4 tool requests now send owner-gated Telegram Approve/Reject buttons; requests expire after 24 hours and stale approval actions are rejected.
- Configure `QUIET_HOURS_START` and `QUIET_HOURS_END` in `.env`; notification delivery uses the configured Telegram owner chat.
- Mocked tests cover quiet-hour policy, priority delivery, approval callbacks, notification persistence, notifier wiring, and expiry; all 50 backend tests pass. Live Telegram verification remains deferred until bot credentials are configured.

- Phase 5 Step 5.1 complete: added an APScheduler 3.x AsyncIOScheduler with a SQLite SQLAlchemy job store, six-hour misfire grace, coalescing, and one instance per task.
- Startup seeds news collection every three hours and the daily briefing at 07:00 in the configured timezone; task runs persist success/failure, summaries or tracebacks, duration, and next run time.
- Added authenticated task CRUD, run-now, per-task run history, and filtered run history endpoints; `/tasks` in Telegram now lists schedules and next run times. Schedules use `cron: 0 7 * * *` or `interval: hours=3`.
- Added `apscheduler>=3.10,<4` for the required persistent scheduler; mocked tests cover schedules, task controls, run history, and failure notifications. All 52 backend tests pass.
- Live scheduled Telegram delivery has not been verified because bot credentials are not configured.

- Phase 5 Step 5.2 complete: startup recovery marks crash-left `running` records as `interrupted` and compares the saved scheduled fire time with the last successful run.
- Tasks with `catch_up` enabled run once after downtime regardless of how many intervals were missed; collection and briefing defaults enable catch-up, and cleanup defaults to off.
- The scheduler preserves future persistent jobs, skips stale due jobs after recovery, and sends one startup summary notification. Added the `catch_up` database migration.
- Tests simulate 10 hours offline, multiple missed intervals, interrupted runs, and an existing database schema; all 55 backend tests pass.
- Real laptop sleep/restart recovery has not been tested; recovery behavior is verified with a simulated outage.

- Phase 5 Step 5.3 complete: added persistent website, RSS keyword, and extracted-page change monitors; each monitor creates its own five-minute scheduled task.
- Website alerts fire after two consecutive failures and once on recovery; RSS and page-change alerts are deduplicated. Only outages use high-priority alerts.
- Registered add/list/remove monitor tools and `/monitor` plus `/monitors` Telegram commands. HTTP checks use 15-second timeouts, at most two retries, a 2 MB page limit, and a five-request concurrency cap.
- Mocked tests cover outage/recovery transitions, page hashing, keyword deduplication, scheduling, and HTTP limits; all 64 backend tests pass. Live external monitoring was not run.

- Phase 5 Step 5.4 complete: added a hidden Windows launcher and installed the per-user `JARVIS` logon task with three one-minute retries and battery operation enabled.
- Added `scripts\backup.ps1`, which uses SQLite's online backup API, verifies integrity, and retains the newest 14 backups; one live backup was created successfully.
- README now documents autostart, backups, and disabling sleep while plugged in. Run `scripts\install_autostart.ps1`, `scripts\backup.ps1`, and `scripts\uninstall_autostart.ps1` as needed.
- Suppressed HTTPX info logs so credential-bearing Telegram URLs are not written to logs; existing credential-shaped log entries were redacted.
- The scheduled task was started and `/health` passed; all 68 backend tests pass. A full Windows reboot and forced-failure retry remain untested.

- Phase 6 Step 6.1 complete: registered `web_search` behind a replaceable search provider and `fetch_page` as read-only tools.
- DDGS search results are normalized to titles, URLs, and snippets. Page fetching uses httpx, checks public DNS destinations and redirects, caps downloads at 5 MB and extracted text at 15,000 characters, and caches extracted text for 24 hours.
- Added `ddgs>=9.16,<10` for key-free multi-engine search; the package uses its bundled `primp` transport for search calls. Page requests remain on httpx.
- Mocked tests cover provider errors, cache expiry, redirect SSRF checks, size limits, retries, and tool registration; all 82 backend tests pass. A live DDGS search returned results, and the canonical FastAPI lifespan page extracted 6,838 characters; another result site returned HTTP 403.

- Phase 6 Step 6.2 complete: added a resumable, background research pipeline that plans questions, searches and fetches sources, checks quoted evidence, compares claims, and writes a linked report.
- Research progress is persisted by stage; normal and deep runs enforce page and LLM call limits. Start research through the registered `start_research` tool with a topic and depth.
- Mocked backend tests pass: 87 passed. The JARVIS task was restarted, `/health` is healthy, and `/api/tools` lists `start_research`.
- Live LLM research was not run; provider behavior and source quality still need a live end-to-end check. Telegram polling starts successfully after restart.

- Phase 6 Step 6.3 complete: research reports now include the required Markdown sections, numbered sources, access dates, optional comparisons, and follow-up questions; each is saved under `data/reports/` and indexed as a compact `research` memory.
- Added `POST /api/research`, `GET /api/research/{id}`, and `GET /api/reports`; Telegram `/research <topic>` starts immediately, and completion sends a summary plus the report file.
- Weekly research is available as a scheduled `research` task with `{topic, depth}` params. Continue a prior report with `previous_report_id` in the API/task or `--from <report_id>` in Telegram.
- Mocked tests pass: 93 backend tests. Live LLM research and Telegram document delivery were not run end to end.

- Phase 7 Step 7.1 complete: added a cached async GitHub REST client for repository search, details, latest releases, 30-day commit counts, open issue counts, README text, and license metadata.
- Registered `github_search_repos`, `github_repo_info`, and `github_latest_release` as level 1 tools. `GITHUB_TOKEN` remains in `.env`; requests use bounded timeouts, two retries, max five concurrent calls, and graceful rate-limit handling.
- Added a one-hour SQLite response cache scoped to the credential identity; no GitHub token is stored or logged. Mocked full backend tests pass: 100 passed.
- Live GitHub API calls were not made; public and authenticated rate-limit behavior remains unverified against the live service.

- Phase 7 Step 7.2 complete: `find_projects(goal, count=5)` asks the smart model for 3-5 search queries, uses registered GitHub tools to collect candidate metadata, then writes three-line verdicts for the ranked finalists.
- Filters remove archived, unlicensed, or stale repositories; `GITHUB_MAX_INACTIVE_DAYS` configures the activity window (default 365 days). Scores combine log-scaled stars, activity, README quality, license, issue health, and fork/star ratio.
- Added Telegram `/findrepos <goal>` with a ranked shortlist table and an explicit note that stars indicate popularity, not quality. Run through the configured smart model and existing `GITHUB_TOKEN` setting.
- Mocked full backend suite passes: 106 tests. Live model and GitHub discovery were not run end to end.

- Phase 7 Step 7.3 complete: Telegram /watch and /unwatch configure release and activity monitors; release tags are persisted and alert once, with fast-model summaries and links. Daily briefings include watched repositories.
- Phase 7 Step 7.4 complete: Sunday 09:00 reports find projects from saved developer preferences and summarize watched framework updates; prior recommendations are excluded.
- Verification: full mocked backend suite passes, 113 tests. No live GitHub or LLM calls were made; scheduled reports use configured credentials at runtime.

- Phase 8 Step 8.1 complete: added protected overview, merged activity, system resource/provider status, paginated/filterable dashboard lists, localhost-only CORS, and persistent quiet-hour, RSS-feed, and tool-allowlist settings.
- Phase 8 Steps 8.2-8.3 complete: built the dark, responsive Next.js dashboard with server-verified API-token login in an httpOnly cookie, a fixed localhost API proxy, overview, news, briefing, research, memory, and system views.
- Phase 8 Step 8.4 complete: added task scheduling/run history, research starts, memory CRUD, approval review with confirmation, and feed/quiet-hour/permission controls. JARVIS is healthy and the dashboard is serving on 127.0.0.1:3000.
- Verification: 116 backend tests pass; `npm run build` and `npm run lint` pass; local login and protected API proxy were checked.

Phase 9 Steps 9.1 and 9.2 complete (9.3 offline STT intentionally skipped as optional): added a Voice page (browser SpeechRecognition/SpeechSynthesis, push-to-talk/toggle, language/voice/rate/mute settings, live transcript, spoken replies, Play briefing) plus a floating mic on every page; added POST /api/briefings/spoken and a markdown-to-spoken-script helper; voice replies are short and markdown/URL-free; level 3/4 voice actions now repeat the action and wait for an explicit yes or Confirm before executing.
How to use: sign in, open Voice (or click the floating mic), allow the microphone, ask a question or press "Play briefing".
Verification: 129 backend tests pass; `npm run build` and `npm run lint` pass; `/voice` builds.
Phase 9 Step 9.3 complete (optional offline STT): added app/voice/stt.py (faster-whisper, CPU int8, lazy model cache), POST /api/voice/transcribe (JSON base64 audio), VOICE_OFFLINE/VOICE_STT_MODEL settings, and backend/requirements-voice.txt; returns 409 when disabled and 503 when the model/dependency is missing.
How to use offline transcription: set VOICE_OFFLINE=true, install backend/requirements-voice.txt, restart, then POST /api/voice/transcribe with {"audio_base64": "...", "language": "ne"}.
Known gaps: Phase 10 deferred per the guide's rule that Phases 1-9 run stably for a couple of weeks; the offline endpoint is not wired into the dashboard UI (which uses browser speech by default) and would need a client change; a real offline Nepali transcription with a downloaded model was not executed in this sandbox; voice needs a Chromium-based browser with mic permission and a configured LLM.

Dashboard autostart toggle: Settings shows On/Off and installs/removes the logon task through a new `POST /api/autostart` endpoint (reuses `install_autostart.ps1` / `uninstall_autostart.ps1`).

Autostart integration verified: wired the autostart router into `backend/app/main.py`, rendered `AutostartPanel` on Settings, and added `python-multipart` to `backend/requirements.txt` (FastAPI multipart dependency required by `/api/voice/transcribe`). Full backend suite: 133 passed; dashboard `npm run lint` and `npm run build` pass. Known gap: autostart still needs a real sign-out/sign-in cycle to prove the logon task starts JARVIS; phone layout has not been exercised in a real browser/device.

Local LLM Part 1: installed llama.cpp b13559 and downloaded `Ternary-Bonsai-2-9B-Q2_0.gguf` to `data/models/`; `.env` now targets `bonsai-9b` on localhost. Start with `llama-server -m data/models/Ternary-Bonsai-2-9B-Q2_0.gguf -c 8192 --no-mmproj --reasoning-budget 0 --host 127.0.0.1 --port 8080 -t 8 -np 1 --alias bonsai-9b`.
Updated planner cues, LLM timeout (600 s), prompt budget (2,500 tokens), system prompt, and added `psutil` to requirements. Benchmarked 4 vs 8 threads: 2.89 vs 2.92 decode tokens/s; first text at 9.59 vs 11.58 s. Kept 8 threads; measured peak server RSS 1.07 GB and 0.73 GB system RAM available after its benchmark.
JARVIS returned a reply through `POST /api/chat` using the local server in 56.72 s. Backend pytest: 135 passed. `docs/LOCAL_LLM_PLAN.md` was absent, so Part 1 followed the plan supplied in chat; offline startup and sign-in startup remain for Part 2.

Local LLM Part 2: `start_hidden.ps1` launches the downloaded Bonsai Q2_0 file with llama-server hidden at 4 threads, waits for local `/health`, then starts the backend. It reuses existing server/backend processes and writes server stderr to `data/logs/llama.log`.
Installed or refreshed the `JARVIS` Scheduled Task for the current user at sign-in with `IgnoreNew` overlap handling. Dashboard startup was left disabled because Part 1 measurements showed tight RAM headroom.
Verified a cold launcher start with outbound proxy requests directed to an unavailable loopback port and Telegram disabled: llama-server loaded the local file, backend `/health` returned 200, and `POST /api/chat` replied in 63.86 s. This exercised startup without model download access.
Full backend pytest: 137 passed. The scheduled task is registered; a full Windows restart/sign-in cycle has not been run.

- Part 3 web crawler verified: 21 enabled RSS feeds in `sources.yaml`, scheduled every three hours, with robots checks, per-site spacing, five-page concurrency, restricted-page skips, 30-day retention, and SQLite FTS search.
- Run one crawl with `.venv\Scripts\python.exe scripts\crawl.py now`; search with `.venv\Scripts\python.exe scripts\crawl.py search "keyword"`. README documents adding sources.
- Full backend suite: 140 passed. A live run saved 190 pages; its large initial backfill was stopped manually, and a keyword search returned two pages in 0.025 seconds.
- No dependency added. Remaining initial-feed URLs can be picked up by later scheduled crawls; external sites may deny access or robots permission.

- Fast answers now search crawler pages fetched within seven days first, then fall back to web search and up to three public pages; regular replies include source links and fetch dates.
- Current-information routing leaves memory and action requests on the existing planner path. Voice fast answers omit Markdown links and keep source metadata in the saved message.
- Use normal chat with a question such as “What is the latest AI news?”; relevant local crawler pages are preferred automatically.
- Backend suite: 146 passed. Live fast-answer search and source quality have not been checked end to end; no dependency was added.
